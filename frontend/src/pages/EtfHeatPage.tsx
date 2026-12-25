import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  InputNumber,
  Row,
  Segmented,
  Slider,
  Space,
  Spin,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import {
  BulbOutlined,
  FireOutlined,
  QuestionCircleOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  SwapOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import {
  A_DOWN_COLOR,
  A_FLAT_COLOR,
  A_UP_COLOR,
  apiFetch,
  fmtNum,
  fmtPct,
  pctColor,
} from '../api';
import ReactEChart from '../components/ReactEChart';

const { Text, Title } = Typography;

interface EtfMemberItem {
  code: string;
  name: string;
  tag: string;
  t0: boolean;
  is_anchor: boolean;
  price: number | null;
  daily_pct: number | null;
  ret_5d: number | null;
  ret_20d: number | null;
  vol_20d: number | null;
  amount_yi: number | null;
}

interface AssetClassCard {
  id: string;
  rank: number;
  name: string;
  short_name: string;
  color: string;
  desc: string;
  anchor_code: string;
  anchor_name: string;
  heat_score: number;
  heat_delta_5d: number;
  level_label: string;
  level_color: string;
  level_bg: string;
  mom_n_pct: number | null;
  vol_ann_pct: number | null;
  anchor_price: number | null;
  anchor_daily_pct: number | null;
  heat_sparkline: number[];
  members: EtfMemberItem[];
}

interface EtfHeatPayload {
  ok: boolean;
  updated_at: string;
  summary: {
    as_of_date: string;
    lookback_days: number;
    hottest_id: string;
    hottest_name: string;
    hottest_score: number;
    hottest_anchor: string;
    hottest_mom_pct: number | null;
    streak_days: number;
    runner_up_name: string;
    runner_up_score: number;
    coldest_name: string;
    coldest_score: number;
    defense_warning: boolean;
  };
  asset_classes: AssetClassCard[];
  backtest: {
    ok: boolean;
    error?: string;
    params: {
      lookback_days: number;
      window: string;
      mode: string;
      mode_label: string;
      mode_desc: string;
      fee_bps: number;
      min_fee_yuan?: number;
      capital_wan?: number;
      rebalance_days: number;
    };
    metrics: {
      total_return_pct: number;
      annual_return_pct: number;
      benchmark_return_pct: number;
      excess_return_pct: number;
      max_drawdown_pct: number;
      benchmark_max_drawdown_pct: number;
      sharpe_ratio: number;
      calmar_ratio: number;
      daily_win_rate_pct: number;
      switch_count: number;
      avg_hold_days: number;
      total_cost_pct: number;
      total_cost_yuan?: number;
      defense_days_pct: number;
      trading_days: number;
      start_date: string;
      end_date: string;
    };
    current_holding: {
      label: string;
      since: string;
      hold_days: number;
      weights: { class_id: string; name: string; weight_pct: number }[];
    };
    curve: {
      dates: string[];
      strategy_pct: number[];
      benchmark_pct: number[];
      excess_pct: number[];
      holdings: string[];
    };
    recent_switches: {
      date: string;
      from_label: string;
      to_label: string;
      turnover_pct: number;
      fee_yuan?: number;
      prev_hold_days: number;
      prev_period_return_pct: number;
      top_heat: number;
    }[];
  };
  stability_audit: {
    rows: {
      lookback_days: number;
      total_return_pct: number;
      excess_return_pct: number;
      max_drawdown_pct: number;
      sharpe_ratio: number;
      switch_count: number;
    }[];
    grade: string;
    verdict: string;
    summary: string;
    positive_ratio_pct: number;
    beat_benchmark_ratio_pct: number;
    return_spread_pct: number;
    best_lookback: number;
    worst_lookback: number;
  };
  mode_compare: {
    mode: string;
    label: string;
    desc: string;
    total_return_pct: number;
    excess_return_pct: number;
    max_drawdown_pct: number;
    sharpe_ratio: number;
    switch_count: number;
    total_cost_pct: number;
    total_cost_yuan?: number;
  }[];
  fee_comparison?: {
    capital_wan: number;
    default_label: string;
    vip_label: string;
    default_cost_yuan: number;
    default_cost_pct: number;
    default_return_pct: number;
    vip_cost_yuan: number;
    vip_cost_pct: number;
    vip_return_pct: number;
    saved_yuan: number;
    saved_ratio_pct: number;
    return_boost_pct: number;
  };
  methodology: {
    formula: string;
    compliance_note: string;
  };
}

type FeeTierKey = 'default' | 'vip';

const FEE_TIERS: Record<
  FeeTierKey,
  { fee_bps: number; min_fee_yuan: number; short: string; label: string; desc: string }
> = {
  default: {
    fee_bps: 3.0,
    min_fee_yuan: 5.0,
    short: '默认 万3(5元起)',
    label: '市场默认（万3 · 5元起收）',
    desc: '场内 ETF 免印花税；按成交额万分之 3 收佣金，单笔不足 5 元按 5 元扣（本金偏小时，“5元低消”会明显拉高实际费率）。',
  },
  vip: {
    fee_bps: 0.5,
    min_fee_yuan: 0.2,
    short: '优惠 万0.5(0.2元起)',
    label: '专属优惠（万0.5 · 0.2元起收）',
    desc: '场内 ETF 免印花税；按成交额万分之 0.5 收佣金，单笔最低仅 0.2 元起收（免除“5元低消”门槛，轮动换仓磨损大幅下降）。',
  },
};

const PLAIN_MODE_INFO: Record<string, { short: string; name: string; desc: string }> = {
  top1: {
    short: '只买第1名',
    name: '只买第1名（激进）',
    desc: '永远把全部资金放在当下热度第 1 的大类里。弹性最大，但如果第一名突然反转，回撤和换仓次数也会更多。',
  },
  top2: {
    short: '买前2名',
    name: '买前2名（均衡）',
    desc: '把资金平分给热度前 2 名大类（各占 50%），不把鸡蛋放一个篮子里，通常能明显减少来回折腾。',
  },
  top2_defense: {
    short: '前2名+躲国债',
    name: '前2名 + 跌了躲国债（稳健）',
    desc: '热度前 2 名里，如果某个大类最近 N 天其实在亏钱，那一半资金自动躲进国债 ETF(511010) 避风头，等市场转暖再回来。',
  },
};

function plainGradeInfo(grade: string): { label: string; color: string; bg: string } {
  if (grade === 'robust') return { label: '规律较稳健', color: '#047857', bg: '#ECFDF5' };
  if (grade === 'moderate') return { label: '对天数有一定敏感', color: '#B45309', bg: '#FFFBEB' };
  return { label: '小心凑巧（天数敏感）', color: '#B91C1C', bg: '#FEF2F2' };
}

function heatShortLabel(score: number): string {
  if (score >= 75) return '很热 · 资金扎堆';
  if (score >= 60) return '偏热 · 趋势偏强';
  if (score >= 42) return '温和 · 震荡轮动';
  return '偏冷 · 关注度低';
}

export const EtfHeatPage: React.FC = () => {
  const [lookbackDays, setLookbackDays] = useState<number>(20);
  const [sliderDays, setSliderDays] = useState<number>(20);
  const [windowRange, setWindowRange] = useState<string>('1y');
  const [mode, setMode] = useState<string>('top2_defense');
  const [feeTier, setFeeTier] = useState<FeeTierKey>('default');
  const [capitalWan, setCapitalWan] = useState<number>(10);
  const [rebalanceDays, setRebalanceDays] = useState<number>(1);
  const [selectedClassId, setSelectedClassId] = useState<string>('');
  const [showAllMembers, setShowAllMembers] = useState<boolean>(false);
  const [memberKeyword, setMemberKeyword] = useState<string>('');

  const [data, setData] = useState<EtfHeatPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string>('');

  const loadWorkspace = useCallback(
    async (opts?: {
      force?: boolean;
      n?: number;
      win?: string;
      m?: string;
      tier?: FeeTierKey;
      cap?: number;
      reb?: number;
    }) => {
      const n = opts?.n ?? lookbackDays;
      const win = opts?.win ?? windowRange;
      const m = opts?.m ?? mode;
      const tier = opts?.tier ?? feeTier;
      const cap = opts?.cap ?? capitalWan;
      const reb = opts?.reb ?? rebalanceDays;
      const force = opts?.force ?? false;
      const tierCfg = FEE_TIERS[tier];

      setLoading(true);
      setErrorMsg('');
      try {
        const res = await apiFetch<EtfHeatPayload>('/api/etf-heat/backtest', {
          method: 'POST',
          body: JSON.stringify({
            lookback_days: n,
            window: win,
            mode: m,
            fee_bps: tierCfg.fee_bps,
            min_fee_yuan: tierCfg.min_fee_yuan,
            capital_wan: cap,
            rebalance_days: reb,
            force,
          }),
        });
        setData(res);
        setSelectedClassId((prev) => {
          if (prev && res.asset_classes.some((c) => c.id === prev)) return prev;
          return res.summary?.hottest_id || res.asset_classes[0]?.id || '';
        });
        if (force) message.success('ETF 实时行情与轮动测算已刷新');
      } catch (err: any) {
        setErrorMsg(err?.message || '加载 ETF 资产热度表失败');
      } finally {
        setLoading(false);
      }
    },
    [lookbackDays, windowRange, mode, feeTier, capitalWan, rebalanceDays],
  );

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const selectedClass = useMemo(() => {
    if (!data?.asset_classes?.length) return null;
    return data.asset_classes.find((c) => c.id === selectedClassId) || data.asset_classes[0];
  }, [data, selectedClassId]);

  const totalMemberCount = useMemo(() => {
    if (!data?.asset_classes?.length) return 0;
    return data.asset_classes.reduce((acc, cls) => acc + (cls.members?.length || 0), 0);
  }, [data]);

  const displayedMembers = useMemo(() => {
    if (!data?.asset_classes?.length) return [];
    const kw = memberKeyword.trim().toLowerCase();
    const useAll = showAllMembers || kw.length > 0;
    const raw = useAll
      ? data.asset_classes.flatMap((cls) =>
          cls.members.map((m) => ({
            ...m,
            class_name: cls.name,
            class_color: cls.color,
            heat_score: cls.heat_score,
            key: `${cls.id}_${m.code}`,
          })),
        )
      : selectedClass
        ? selectedClass.members.map((m) => ({
            ...m,
            class_name: selectedClass.name,
            class_color: selectedClass.color,
            heat_score: selectedClass.heat_score,
            key: `${selectedClass.id}_${m.code}`,
          }))
        : [];
    if (!kw) return raw;
    return raw.filter(
      (item) =>
        item.code.toLowerCase().includes(kw) ||
        item.name.toLowerCase().includes(kw) ||
        item.tag.toLowerCase().includes(kw) ||
        item.class_name.toLowerCase().includes(kw),
    );
  }, [data, selectedClass, showAllMembers, memberKeyword]);

  // 1. 干净无遮挡的半圆温度仪表盘（去掉穿字指针与重叠刻度，文字居中清晰呼吸）
  const gaugeOption = useMemo(() => {
    const score = data?.summary?.hottest_score ?? 50;
    const hottestName = data?.summary?.hottest_name ?? '--';
    const arcColor =
      score >= 75 ? '#DC2626' : score >= 60 ? '#EA580C' : score >= 42 ? '#2563EB' : '#059669';
    return {
      series: [
        {
          type: 'gauge',
          startAngle: 200,
          endAngle: -20,
          min: 0,
          max: 100,
          radius: '92%',
          center: ['50%', '62%'],
          progress: {
            show: true,
            width: 18,
            roundCap: true,
            itemStyle: { color: arcColor },
          },
          pointer: { show: false },
          axisLine: {
            roundCap: true,
            lineStyle: {
              width: 18,
              color: [[1, '#EEF2F7']],
            },
          },
          axisTick: { show: false },
          splitLine: { show: false },
          axisLabel: { show: false },
          title: {
            show: true,
            offsetCenter: [0, '24%'],
            color: '#475569',
            fontSize: 13.5,
            fontWeight: 600,
          },
          detail: {
            valueAnimation: true,
            fontSize: 36,
            fontWeight: 800,
            offsetCenter: [0, '-8%'],
            color: arcColor,
            formatter: (v: number) => `${v.toFixed(1)}`,
          },
          data: [{ value: score, name: `当前最热：${hottestName}` }],
        },
      ],
    };
  }, [data]);

  // 2. 三线净值回测曲线 Option
  const curveOption = useMemo(() => {
    const curve = data?.backtest?.curve;
    if (!curve?.dates?.length) return null;
    return {
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'rgba(15, 23, 42, 0.94)',
        borderWidth: 0,
        textStyle: { color: '#F8FAFC', fontSize: 12 },
        formatter: (params: any[]) => {
          if (!params?.length) return '';
          const idx = params[0].dataIndex;
          const date = curve.dates[idx];
          const hold = curve.holdings[idx] || '--';
          const lines = params.map((p) => {
            const val = typeof p.value === 'number' ? `${p.value >= 0 ? '+' : ''}${p.value.toFixed(2)}%` : '--';
            return `<div style="display:flex;justify-content:space-between;gap:16px;margin-top:3px;">
              <span>${p.marker}${p.seriesName}</span>
              <span style="font-weight:700;">${val}</span>
            </div>`;
          });
          return `<div style="font-weight:700;margin-bottom:4px;">${date}</div>
            <div style="color:#93C5FD;font-size:11.5px;margin-bottom:4px;">当日持仓：${hold}</div>
            ${lines.join('')}`;
        },
      },
      legend: {
        top: 2,
        left: 0,
        itemWidth: 14,
        itemHeight: 8,
        textStyle: { color: '#475569', fontSize: 12 },
      },
      grid: { left: 48, right: 18, top: 36, bottom: 28 },
      xAxis: {
        type: 'category',
        data: curve.dates,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#CBD5E1' } },
        axisLabel: { color: '#64748B', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: {
          color: '#64748B',
          fontSize: 11,
          formatter: (v: number) => `${v > 0 ? '+' : ''}${v}%`,
        },
        splitLine: { lineStyle: { color: '#F1F5F9', type: 'dashed' } },
      },
      series: [
        {
          name: '轮动策略(扣完手续费)',
          type: 'line',
          data: curve.strategy_pct,
          showSymbol: false,
          smooth: false,
          lineStyle: { width: 2.5, color: '#1D4ED8' },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: 'rgba(29, 78, 216, 0.16)' },
                { offset: 1, color: 'rgba(29, 78, 216, 0.01)' },
              ],
            },
          },
        },
        {
          name: '一直拿着沪深300(510300)',
          type: 'line',
          data: curve.benchmark_pct,
          showSymbol: false,
          lineStyle: { width: 1.8, color: '#94A3B8', type: 'dashed' },
        },
        {
          name: '比沪深300多赚',
          type: 'line',
          data: curve.excess_pct,
          showSymbol: false,
          lineStyle: { width: 1.6, color: '#EA580C' },
        },
      ],
    };
  }, [data]);

  // 3. 参数稳健性柱状图 Option
  const stabilityOption = useMemo(() => {
    const rows = data?.stability_audit?.rows || [];
    if (!rows.length) return null;
    return {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (params: any[]) => {
          if (!params?.length) return '';
          const idx = params[0].dataIndex;
          const r = rows[idx];
          return `<div style="font-weight:700;margin-bottom:4px;">按近 ${r.lookback_days} 个交易日算热度</div>
            <div>策略累计收益：<b>${fmtPct(r.total_return_pct)}</b></div>
            <div>比沪深300多赚：<b>${fmtPct(r.excess_return_pct)}</b></div>
            <div>最惨亏过（最大回撤）：<b>${fmtPct(r.max_drawdown_pct)}</b></div>
            <div>性价比(夏普)：<b>${fmtNum(r.sharpe_ratio, 2)}</b> · 换仓 <b>${r.switch_count}</b> 次</div>`;
        },
      },
      legend: {
        top: 0,
        right: 8,
        textStyle: { color: '#475569', fontSize: 11.5 },
      },
      grid: { left: 46, right: 16, top: 32, bottom: 26 },
      xAxis: {
        type: 'category',
        data: rows.map((r) => `${r.lookback_days}天`),
        axisLine: { lineStyle: { color: '#CBD5E1' } },
        axisLabel: { color: '#475569', fontSize: 11.5, fontWeight: 600 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: '#64748B', fontSize: 11, formatter: (v: number) => `${v}%` },
        splitLine: { lineStyle: { color: '#F1F5F9', type: 'dashed' } },
      },
      series: [
        {
          name: '累计收益(%)',
          type: 'bar',
          barMaxWidth: 26,
          data: rows.map((r) => ({
            value: r.total_return_pct,
            itemStyle: {
              borderRadius: [5, 5, 0, 0],
              color:
                r.lookback_days === lookbackDays
                  ? '#1D4ED8'
                  : r.total_return_pct >= 0
                    ? 'rgba(37, 99, 235, 0.42)'
                    : 'rgba(24, 121, 78, 0.45)',
            },
          })),
        },
        {
          name: '比沪深300多赚(%)',
          type: 'bar',
          barMaxWidth: 18,
          data: rows.map((r) => ({
            value: r.excess_return_pct,
            itemStyle: {
              borderRadius: [5, 5, 0, 0],
              color: r.excess_return_pct >= 0 ? '#F59E0B' : '#94A3B8',
            },
          })),
        },
      ],
    };
  }, [data, lookbackDays]);

  const memberColumns = [
    {
      title: '代表 ETF',
      dataIndex: 'name',
      key: 'name',
      render: (_: any, r: any) => (
        <Space size={6} wrap>
          <span style={{ fontWeight: 700, color: '#0F172A' }}>{r.name}</span>
          <Text type="secondary" className="financial-num" style={{ fontSize: 12 }}>
            {r.code}
          </Text>
          {r.is_anchor && (
            <Tooltip title="这个大类的热度分数，就是以这只最具代表性的龙头 ETF 作为基准算出来的">
              <Tag color="blue" style={{ marginInlineEnd: 0, fontSize: 11, cursor: 'help' }}>
                主力代表
              </Tag>
            </Tooltip>
          )}
          {r.t0 && (
            <Tooltip title="支持 T+0：当天买入、当天就能卖出，资金更灵活">
              <Tag color="gold" style={{ marginInlineEnd: 0, fontSize: 11, cursor: 'help' }}>
                T+0
              </Tag>
            </Tooltip>
          )}
        </Space>
      ),
    },
    ...(showAllMembers || memberKeyword.trim().length > 0
      ? [
          {
            title: '所属大类',
            dataIndex: 'class_name',
            key: 'class_name',
            width: 100,
            render: (val: string, r: any) => (
              <Tag bordered={false} style={{ background: '#F1F5F9', color: r.class_color, fontWeight: 600 }}>
                {val}
              </Tag>
            ),
          },
        ]
      : []),
    {
      title: '主要投什么',
      dataIndex: 'tag',
      key: 'tag',
      width: 104,
      render: (v: string) => <Tag bordered={false}>{v}</Tag>,
    },
    {
      title: '最新价',
      dataIndex: 'price',
      key: 'price',
      align: 'right' as const,
      width: 88,
      render: (v: number | null) => <span className="financial-num">{fmtNum(v, 3)}</span>,
    },
    {
      title: '今天涨跌',
      dataIndex: 'daily_pct',
      key: 'daily_pct',
      align: 'right' as const,
      width: 94,
      render: (v: number | null) => (
        <span className="financial-num" style={{ color: pctColor(v), fontWeight: 700 }}>
          {fmtPct(v)}
        </span>
      ),
    },
    {
      title: '近5天',
      dataIndex: 'ret_5d',
      key: 'ret_5d',
      align: 'right' as const,
      width: 86,
      render: (v: number | null) => (
        <span className="financial-num" style={{ color: pctColor(v) }}>
          {fmtPct(v)}
        </span>
      ),
    },
    {
      title: '近20天',
      dataIndex: 'ret_20d',
      key: 'ret_20d',
      align: 'right' as const,
      width: 90,
      render: (v: number | null) => (
        <span className="financial-num" style={{ color: pctColor(v), fontWeight: 600 }}>
          {fmtPct(v)}
        </span>
      ),
    },
    {
      title: (
        <Tooltip title="数字越大，说明这只 ETF 上下颠簸越剧烈。一般国债 2%–5%，宽基股票 15%–25%，主题行业 25% 以上。">
          <span style={{ cursor: 'help' }}>
            颠簸程度 <QuestionCircleOutlined style={{ fontSize: 11, color: '#94A3B8' }} />
          </span>
        </Tooltip>
      ),
      dataIndex: 'vol_20d',
      key: 'vol_20d',
      align: 'right' as const,
      width: 112,
      render: (v: number | null) => <span className="financial-num">{v != null ? `${v.toFixed(1)}%` : '--'}</span>,
    },
    {
      title: '日成交额',
      dataIndex: 'amount_yi',
      key: 'amount_yi',
      align: 'right' as const,
      width: 90,
      render: (v: number | null) => <span className="financial-num">{v != null ? `${v.toFixed(2)}亿` : '--'}</span>,
    },
  ];

  const switchColumns = [
    {
      title: '换仓日期',
      dataIndex: 'date',
      key: 'date',
      width: 106,
      render: (v: string) => <span className="financial-num">{v}</span>,
    },
    {
      title: '怎么换的',
      key: 'path',
      render: (_: any, r: any) => (
        <Space size={6} wrap>
          <Text type="secondary">{r.from_label}</Text>
          <SwapOutlined style={{ color: '#94A3B8', fontSize: 12 }} />
          <Text strong style={{ color: '#1D4ED8' }}>
            {r.to_label}
          </Text>
        </Space>
      ),
    },
    {
      title: '换仓比例',
      dataIndex: 'turnover_pct',
      key: 'turnover_pct',
      align: 'right' as const,
      width: 80,
      render: (v: number) => <span className="financial-num">{v}%</span>,
    },
    {
      title: '本次佣金',
      dataIndex: 'fee_yuan',
      key: 'fee_yuan',
      align: 'right' as const,
      width: 84,
      render: (v?: number) => (
        <span className="financial-num" style={{ color: '#475569' }}>
          {v != null ? `¥${v.toFixed(2)}` : '--'}
        </span>
      ),
    },
    {
      title: '上笔拿了',
      dataIndex: 'prev_hold_days',
      key: 'prev_hold_days',
      align: 'right' as const,
      width: 86,
      render: (v: number) => <span className="financial-num">{v} 天</span>,
    },
    {
      title: '上笔赚/亏',
      dataIndex: 'prev_period_return_pct',
      key: 'prev_period_return_pct',
      align: 'right' as const,
      width: 100,
      render: (v: number) => (
        <span className="financial-num" style={{ color: pctColor(v), fontWeight: 700 }}>
          {fmtPct(v)}
        </span>
      ),
    },
  ];

  const metrics = data?.backtest?.metrics;
  const audit = data?.stability_audit;
  const gradeUI = plainGradeInfo(audit?.grade || 'moderate');
  const currentModeInfo = PLAIN_MODE_INFO[mode] || PLAIN_MODE_INFO.top2_defense;

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {/* 顶部标题 + 30 秒新手白话导览 */}
      <Card
        size="small"
        style={{ borderRadius: 12, border: '1px solid #E2E8F0' }}
        bodyStyle={{ padding: '14px 18px' }}
      >
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
          }}
        >
          <div>
            <Space size={8} align="center" wrap>
              <FireOutlined style={{ color: '#DC2626', fontSize: 20 }} />
              <Title level={4} style={{ margin: 0, color: '#0F172A' }}>
                ETF 资产热度表
              </Title>
              <Tag color="blue" bordered={false} style={{ fontWeight: 600 }}>
                {data?.asset_classes?.length || 9} 大类 · {totalMemberCount || 71} 只场内 ETF · 历史轮动测算
              </Tag>
            </Space>
            <div style={{ marginTop: 4, fontSize: 13, color: '#475569' }}>
              一眼看清最近资金都在往哪类 ETF 跑，并算清楚“跟着最热的大类买”过去扣完手续费后到底赚不赚钱、最惨亏过多少。
            </div>
          </div>

          <Space size={10}>
            {data?.summary?.as_of_date && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                行情截至 {data.summary.as_of_date} · 更新 {data.updated_at.slice(11, 16)}
              </Text>
            )}
            <Button
              icon={<ReloadOutlined />}
              loading={loading}
              onClick={() => void loadWorkspace({ force: true })}
            >
              刷新实盘
            </Button>
          </Space>
        </div>

        {/* 30 秒白话看懂提示条 */}
        <Row gutter={[10, 10]} style={{ marginTop: 12 }}>
          {[
            {
              step: '1. 先看温度（0–100分）',
              text: '分数越高 = 最近涨得更顺、颠簸更小、成交更活跃。75分以上偏热，40分以下偏冷。',
            },
            {
              step: '2. 点卡片看具体 ETF',
              text: '每个大类下面都是能直接买卖的头部场内 ETF，带 T+0 标签的当天买了当天就能卖。',
            },
            {
              step: '3. 拉到底部验真假',
              text: '下面自带“扣手续费历史测算”和“换天数防凑巧体检”，帮你避开只秀单一好看数据的坑。',
            },
          ].map((tip) => (
            <Col xs={24} md={8} key={tip.step}>
              <div
                style={{
                  background: '#F8FAFC',
                  border: '1px solid #E2E8F0',
                  borderRadius: 8,
                  padding: '8px 11px',
                  fontSize: 12,
                  color: '#475569',
                  lineHeight: 1.5,
                  height: '100%',
                }}
              >
                <div style={{ fontWeight: 700, color: '#0F172A', marginBottom: 2 }}>
                  <BulbOutlined style={{ color: '#D97706', marginRight: 5 }} />
                  {tip.step}
                </div>
                {tip.text}
              </div>
            </Col>
          ))}
        </Row>
      </Card>

      {errorMsg && <Alert type="error" showIcon message={errorMsg} />}

      {loading && !data ? (
        <Card style={{ borderRadius: 12, textAlign: 'center', padding: '72px 0' }}>
          <Spin size="large" tip="正在拉取全市场 9 大类 71 只场内 ETF 实时行情并计算热度与历史测算..." />
        </Card>
      ) : !data ? (
        <Card style={{ borderRadius: 12 }}>
          <Empty description="暂无 ETF 资产热度数据" />
        </Card>
      ) : (
        <>
          {/* 第一屏：左侧温度计 + 右侧 8 大类热度矩阵 */}
          <Row gutter={[16, 16]}>
            <Col xs={24} lg={8}>
              <Card
                style={{ borderRadius: 12, height: '100%', border: '1px solid #E2E8F0' }}
                bodyStyle={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', height: '100%' }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <Text strong style={{ fontSize: 15, color: '#0F172A' }}>
                    当下最热资产温度计
                  </Text>
                  <Tag color="volcano" bordered={false} style={{ fontWeight: 700, marginInlineEnd: 0 }}>
                    连续霸榜 {data.summary.streak_days} 天
                  </Tag>
                </div>

                {/* 无重叠半圆温度计 */}
                <ReactEChart option={gaugeOption} style={{ height: 190 }} />

                {/* 清晰的温区标尺（完全不与仪表盘重叠） */}
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '0 18px',
                    marginTop: -12,
                    marginBottom: 12,
                    fontSize: 11.5,
                    color: '#94A3B8',
                  }}
                >
                  <span>0 · 偏冷</span>
                  <span style={{ color: '#475569', fontWeight: 600 }}>
                    {heatShortLabel(data.summary.hottest_score)}
                  </span>
                  <span>100 · 极热</span>
                </div>

                {/* 人话一句总结 */}
                <div
                  style={{
                    background: '#FFF7ED',
                    border: '1px solid #FED7AA',
                    borderRadius: 8,
                    padding: '8px 11px',
                    fontSize: 12.5,
                    color: '#9A3412',
                    lineHeight: 1.5,
                    marginBottom: 10,
                  }}
                >
                  <b>人话解读：</b>目前 <b>{data.summary.hottest_name}</b> 热度最高（已连续 {data.summary.streak_days} 个交易日排第 1），
                  其次是 <b>{data.summary.runner_up_name}</b>；最冷门的是 <b>{data.summary.coldest_name}</b>。
                </div>

                <div
                  style={{
                    background: '#F8FAFC',
                    border: '1px solid #E2E8F0',
                    borderRadius: 10,
                    padding: '10px 12px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                    fontSize: 12.5,
                    marginTop: 'auto',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <Text type="secondary">主力代表 ETF</Text>
                    <Text strong>{data.summary.hottest_anchor}</Text>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <Text type="secondary">近 {lookbackDays} 天累计涨跌</Text>
                    <Text strong style={{ color: pctColor(data.summary.hottest_mom_pct) }}>
                      {fmtPct(data.summary.hottest_mom_pct)}
                    </Text>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <Text type="secondary">紧随其后（第 2 名）</Text>
                    <Text strong>
                      {data.summary.runner_up_name} ({data.summary.runner_up_score.toFixed(1)}分)
                    </Text>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <Text type="secondary">目前最冷门</Text>
                    <Text style={{ color: '#059669', fontWeight: 600 }}>
                      {data.summary.coldest_name} ({data.summary.coldest_score.toFixed(1)}分)
                    </Text>
                  </div>
                </div>

                {data.summary.defense_warning && (
                  <Alert
                    style={{ marginTop: 10, borderRadius: 8 }}
                    type="warning"
                    showIcon
                    message="避险提示：连最热的大类最近都在跌，稳健模式下模型会自动躲进国债 ETF 避风头。"
                  />
                )}
              </Card>
            </Col>

            <Col xs={24} lg={16}>
              <Card
                style={{ borderRadius: 12, height: '100%', border: '1px solid #E2E8F0' }}
                bodyStyle={{ padding: '16px 18px' }}
              >
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    marginBottom: 12,
                    flexWrap: 'wrap',
                    gap: 8,
                  }}
                >
                  <Space size={6}>
                    <Text strong style={{ fontSize: 15, color: '#0F172A' }}>
                      {data.asset_classes.length} 大类 ETF 热度排行（点卡片看下面具体 ETF）
                    </Text>
                    <Tooltip title="热度分综合了近 N 天涨幅、涨得稳不稳（波动大小）、近 5 天走势和成交活跃度，满分 100 分。">
                      <QuestionCircleOutlined style={{ color: '#94A3B8', cursor: 'help' }} />
                    </Tooltip>
                  </Space>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    统计周期：近 {lookbackDays} 个交易日 · 共 {totalMemberCount} 只标的
                  </Text>
                </div>

                <Row gutter={[10, 10]}>
                  {data.asset_classes.map((cls) => {
                    const isSelected = cls.id === selectedClass?.id && !showAllMembers && !memberKeyword.trim();
                    const deltaSign = cls.heat_delta_5d > 0 ? '+' : '';
                    return (
                      <Col xs={12} sm={8} key={cls.id}>
                        <div
                          onClick={() => {
                            setMemberKeyword('');
                            setShowAllMembers(false);
                            setSelectedClassId(cls.id);
                          }}
                          style={{
                            cursor: 'pointer',
                            borderRadius: 10,
                            padding: '11px 12px',
                            background: isSelected ? '#EFF6FF' : '#FFFFFF',
                            border: isSelected ? '1.5px solid #2563EB' : '1px solid #E2E8F0',
                            transition: 'all 0.15s ease',
                            height: '100%',
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <Space size={6}>
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  justifyContent: 'center',
                                  width: 20,
                                  height: 20,
                                  borderRadius: 6,
                                  fontSize: 11,
                                  fontWeight: 800,
                                  background: cls.rank <= 2 ? '#FEF2F2' : '#F1F5F9',
                                  color: cls.rank <= 2 ? '#DC2626' : '#475569',
                                }}
                              >
                                {cls.rank}
                              </span>
                              <span style={{ fontWeight: 700, fontSize: 13.5, color: '#0F172A' }}>
                                {cls.name}
                              </span>
                            </Space>
                            <span style={{ fontSize: 11, color: '#94A3B8' }}>{cls.members.length}只</span>
                          </div>

                          <div
                            style={{
                              display: 'flex',
                              alignItems: 'baseline',
                              justifyContent: 'space-between',
                              marginTop: 8,
                            }}
                          >
                            <span
                              className="financial-num"
                              style={{ fontSize: 22, fontWeight: 800, color: cls.level_color, lineHeight: 1.1 }}
                            >
                              {cls.heat_score.toFixed(1)}
                            </span>
                            <Tooltip title="对比 5 个交易日前的温度变化：正数表示升温，负数表示降温">
                              <span
                                className="financial-num"
                                style={{
                                  fontSize: 11.5,
                                  fontWeight: 600,
                                  cursor: 'help',
                                  color:
                                    cls.heat_delta_5d > 0
                                      ? A_UP_COLOR
                                      : cls.heat_delta_5d < 0
                                        ? A_DOWN_COLOR
                                        : A_FLAT_COLOR,
                                }}
                              >
                                5日{cls.heat_delta_5d >= 0 ? '升' : '降'} {deltaSign}
                                {cls.heat_delta_5d.toFixed(1)}
                              </span>
                            </Tooltip>
                          </div>

                          <div
                            style={{
                              height: 5,
                              background: '#F1F5F9',
                              borderRadius: 999,
                              overflow: 'hidden',
                              marginTop: 6,
                            }}
                          >
                            <div
                              style={{
                                width: `${Math.max(5, Math.min(100, cls.heat_score))}%`,
                                height: '100%',
                                background: cls.level_color,
                                borderRadius: 999,
                              }}
                            />
                          </div>

                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              marginTop: 8,
                              fontSize: 11.5,
                            }}
                          >
                            <Text type="secondary" ellipsis style={{ maxWidth: '52%' }}>
                              {cls.anchor_name}
                            </Text>
                            <span
                              className="financial-num"
                              style={{ color: pctColor(cls.mom_n_pct), fontWeight: 700 }}
                              title={`近${lookbackDays}天涨跌`}
                            >
                              {lookbackDays}日 {fmtPct(cls.mom_n_pct)}
                            </span>
                          </div>

                          <div style={{ marginTop: 4, display: 'flex', justifyContent: 'space-between', fontSize: 11 }}>
                            <span
                              style={{
                                padding: '1px 6px',
                                borderRadius: 4,
                                background: cls.level_bg,
                                color: cls.level_color,
                                fontWeight: 600,
                              }}
                            >
                              {cls.level_label.split(' · ')[0]}
                            </span>
                            <span className="financial-num" style={{ color: pctColor(cls.anchor_daily_pct) }}>
                              今天 {fmtPct(cls.anchor_daily_pct)}
                            </span>
                          </div>
                        </div>
                      </Col>
                    );
                  })}
                </Row>
              </Card>
            </Col>
          </Row>

          {/* 第二屏：代表 ETF 穿透明细 */}
          <Card
            style={{ borderRadius: 12, border: '1px solid #E2E8F0' }}
            bodyStyle={{ padding: '16px 18px' }}
          >
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 10,
                marginBottom: 12,
              }}
            >
              <div>
                <Space size={8} align="center" wrap>
                  <Text strong style={{ fontSize: 15, color: '#0F172A' }}>
                    {memberKeyword.trim()
                      ? `全市场搜索 “${memberKeyword.trim()}”（命中 ${displayedMembers.length} 只）`
                      : showAllMembers
                        ? `全部 ${data.asset_classes.length} 大类代表 ETF（共 ${totalMemberCount} 只高流动性场内标的）`
                        : `${selectedClass?.name || ''} · 对应代表 ETF（${selectedClass?.members?.length || 0} 只）`}
                  </Text>
                  {!showAllMembers && !memberKeyword.trim() && selectedClass && (
                    <Tag bordered={false} style={{ background: selectedClass.level_bg, color: selectedClass.level_color }}>
                      热度 {selectedClass.heat_score.toFixed(1)}分 · {heatShortLabel(selectedClass.heat_score)}
                    </Tag>
                  )}
                </Space>
                {!showAllMembers && !memberKeyword.trim() && selectedClass && (
                  <div style={{ fontSize: 12.5, color: '#64748B', marginTop: 2 }}>{selectedClass.desc}</div>
                )}
              </div>

              <Space size={8} wrap>
                <Input
                  allowClear
                  size="small"
                  prefix={<SearchOutlined style={{ color: '#94A3B8' }} />}
                  placeholder="搜代码/名称，如 1000 / 500 / 纳指"
                  value={memberKeyword}
                  onChange={(e) => setMemberKeyword(e.target.value)}
                  style={{ width: 220 }}
                />
                <Segmented
                  size="small"
                  value={showAllMembers ? 'all' : 'selected'}
                  onChange={(v) => {
                    setMemberKeyword('');
                    setShowAllMembers(v === 'all');
                  }}
                  options={[
                    { value: 'selected', label: `当前大类 (${selectedClass?.members?.length || 0}只)` },
                    { value: 'all', label: `查看全部 ${totalMemberCount} 只` },
                  ]}
                />
              </Space>
            </div>

            <Table
              size="small"
              rowKey="key"
              pagination={showAllMembers ? { pageSize: 15, size: 'small', hideOnSinglePage: true, showTotal: (t) => `共 ${t} 只` } : false}
              columns={memberColumns}
              dataSource={displayedMembers}
              scroll={{ x: 760 }}
            />
          </Card>

          {/* 第三屏：新手友好的历史轮动测算 */}
          <Card
            style={{ borderRadius: 12, border: '1px solid #E2E8F0' }}
            bodyStyle={{ padding: '16px 18px' }}
          >
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 12,
                marginBottom: 14,
              }}
            >
              <Space size={8} align="center" wrap>
                <ThunderboltOutlined style={{ color: '#1D4ED8', fontSize: 18 }} />
                <Text strong style={{ fontSize: 16, color: '#0F172A' }}>
                  历史轮动测算：跟着“最热”买，过去赚不赚钱？
                </Text>
                {data.backtest?.current_holding?.label && (
                  <Tag color="processing" bordered={false} style={{ fontWeight: 600 }}>
                    按当前规则正在持有：{data.backtest.current_holding.label}（已拿 {data.backtest.current_holding.hold_days} 天）
                  </Tag>
                )}
              </Space>

              <Segmented
                value={windowRange}
                onChange={(v) => setWindowRange(String(v))}
                options={[
                  { value: '1y', label: '回看近 1 年' },
                  { value: '3y', label: '回看近 3 年' },
                ]}
              />
            </div>

            {/* 参数控制区（全白话标签 + 真实 ETF 佣金与起收门槛） */}
            <div
              style={{
                background: '#F8FAFC',
                border: '1px solid #E2E8F0',
                borderRadius: 10,
                padding: '12px 14px',
                marginBottom: 12,
              }}
            >
              <Row gutter={[16, 12]} align="middle">
                <Col xs={24} md={10}>
                  <div style={{ fontSize: 12, color: '#64748B', marginBottom: 6 }}>选择玩法</div>
                  <Segmented
                    block
                    value={mode}
                    onChange={(v) => setMode(String(v))}
                    options={[
                      { value: 'top1', label: PLAIN_MODE_INFO.top1.short },
                      { value: 'top2', label: PLAIN_MODE_INFO.top2.short },
                      { value: 'top2_defense', label: PLAIN_MODE_INFO.top2_defense.short },
                    ]}
                  />
                </Col>

                <Col xs={24} md={9}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: '#64748B', marginBottom: 2 }}>
                    <span>看近多少天算热度（默认 20 天≈1个月）</span>
                    <Space size={6}>
                      {[15, 20, 30].map((preset) => (
                        <a
                          key={preset}
                          style={{
                            fontSize: 11.5,
                            fontWeight: lookbackDays === preset ? 700 : 400,
                            color: lookbackDays === preset ? '#1D4ED8' : '#64748B',
                          }}
                          onClick={() => {
                            setSliderDays(preset);
                            setLookbackDays(preset);
                          }}
                        >
                          {preset}天
                        </a>
                      ))}
                    </Space>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <Slider
                      style={{ flex: 1, margin: '4px 0' }}
                      min={10}
                      max={40}
                      value={sliderDays}
                      onChange={(v) => setSliderDays(v)}
                      onChangeComplete={(v) => setLookbackDays(v)}
                    />
                    <InputNumber
                      size="small"
                      min={10}
                      max={40}
                      value={sliderDays}
                      style={{ width: 64 }}
                      onChange={(v) => {
                        if (typeof v === 'number' && v >= 10 && v <= 40) {
                          setSliderDays(v);
                          setLookbackDays(v);
                        }
                      }}
                    />
                  </div>
                </Col>

                <Col xs={24} md={5}>
                  <div style={{ fontSize: 12, color: '#64748B', marginBottom: 6 }}>多久检查换仓</div>
                  <Segmented
                    size="small"
                    block
                    value={rebalanceDays}
                    onChange={(v) => setRebalanceDays(Number(v))}
                    options={[
                      { value: 1, label: '每天' },
                      { value: 5, label: '每周(5天)' },
                    ]}
                  />
                </Col>
              </Row>

              <Row gutter={[16, 10]} align="middle" style={{ marginTop: 10, paddingTop: 10, borderTop: '1px dashed #E2E8F0' }}>
                <Col xs={24} md={12}>
                  <div style={{ fontSize: 12, color: '#64748B', marginBottom: 6 }}>
                    <Tooltip title="场内 ETF 交易免收印花税。默认市场佣金按万3、单笔最低5元起收；专属优惠可享万0.5、单笔最低0.2元起收。">
                      <span style={{ cursor: 'help' }}>
                        ETF 佣金档位（场内免印花税） <QuestionCircleOutlined style={{ fontSize: 11, color: '#94A3B8' }} />
                      </span>
                    </Tooltip>
                  </div>
                  <Segmented
                    block
                    value={feeTier}
                    onChange={(v) => setFeeTier(v as FeeTierKey)}
                    options={[
                      { value: 'default', label: FEE_TIERS.default.short },
                      { value: 'vip', label: FEE_TIERS.vip.short },
                    ]}
                  />
                </Col>

                <Col xs={24} md={12}>
                  <div style={{ fontSize: 12, color: '#64748B', marginBottom: 6 }}>
                    <Tooltip title="因为市场默认有“单笔最低 5 元”门槛（单笔成交不到 1.67 万元都要按 5 元扣），不同本金下实际省下的手续费比例差别很大。">
                      <span style={{ cursor: 'help' }}>
                        模拟投入本金（实算 5 元起收影响） <QuestionCircleOutlined style={{ fontSize: 11, color: '#94A3B8' }} />
                      </span>
                    </Tooltip>
                  </div>
                  <Segmented
                    block
                    value={capitalWan}
                    onChange={(v) => setCapitalWan(Number(v))}
                    options={[
                      { value: 5, label: '5万' },
                      { value: 10, label: '10万' },
                      { value: 30, label: '30万' },
                      { value: 100, label: '100万' },
                    ]}
                  />
                </Col>
              </Row>

              <div style={{ marginTop: 8, fontSize: 12.5, color: '#475569', lineHeight: 1.55 }}>
                <div>
                  <b>当前玩法（{currentModeInfo.name}）：</b>
                  {currentModeInfo.desc}
                </div>
                <div style={{ marginTop: 2 }}>
                  <b>当前计费（{FEE_TIERS[feeTier].label}）：</b>
                  {FEE_TIERS[feeTier].desc}
                </div>
              </div>
            </div>

            {/* 佣金省钱实算对比条 */}
            {data.fee_comparison && (
              <div
                style={{
                  background: feeTier === 'vip' ? '#ECFDF5' : '#FFFBEB',
                  border: feeTier === 'vip' ? '1px solid #A7F3D0' : '1px solid #FDE68A',
                  borderRadius: 10,
                  padding: '10px 14px',
                  marginBottom: 16,
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                }}
              >
                <div style={{ fontSize: 12.5, color: '#1E293B', lineHeight: 1.6 }}>
                  <div style={{ fontWeight: 700, color: feeTier === 'vip' ? '#047857' : '#B45309', marginBottom: 2 }}>
                    ETF 佣金实算对比（模拟本金 {data.fee_comparison.capital_wan} 万元 · 同一套历史换仓）
                  </div>
                  <div>
                    市场默认（万3 · 5元起）累计花掉{' '}
                    <b className="financial-num">¥{data.fee_comparison.default_cost_yuan.toFixed(2)}</b>
                    （占本金 {data.fee_comparison.default_cost_pct.toFixed(2)}%），换用专属优惠（万0.5 · 0.2元起）仅需{' '}
                    <b className="financial-num" style={{ color: '#047857' }}>
                      ¥{data.fee_comparison.vip_cost_yuan.toFixed(2)}
                    </b>
                    （{data.fee_comparison.vip_cost_pct.toFixed(2)}%）—— 直接省下{' '}
                    <b className="financial-num" style={{ color: '#DC2626' }}>
                      ¥{data.fee_comparison.saved_yuan.toFixed(2)}
                    </b>
                    （省佣 <b className="financial-num">{data.fee_comparison.saved_ratio_pct.toFixed(1)}%</b>
                    {data.fee_comparison.return_boost_pct > 0
                      ? `，净收益多留 +${data.fee_comparison.return_boost_pct.toFixed(2)}%`
                      : ''}
                    ）。
                  </div>
                </div>

                <Button
                  size="small"
                  type={feeTier === 'default' ? 'primary' : 'default'}
                  onClick={() => setFeeTier(feeTier === 'default' ? 'vip' : 'default')}
                >
                  {feeTier === 'default' ? '一键切到 万0.5(0.2元起) 省钱试算' : '切回 万3(5元起) 对比市场默认'}
                </Button>
              </div>
            )}

            {/* 6 维白话成绩单 */}
            {metrics && (
              <Row gutter={[10, 10]} style={{ marginBottom: 16 }}>
                {[
                  {
                    title: '策略总收益（扣完手续费）',
                    tip: '严格按昨天收盘算信号、今天实盘生效，并按当前佣金档位与起收门槛真实扣费。',
                    value: fmtPct(metrics.total_return_pct),
                    sub: `折合每年约 ${fmtPct(metrics.annual_return_pct)}`,
                    color: pctColor(metrics.total_return_pct),
                  },
                  {
                    title: '比买沪深300多赚',
                    tip: '正数说明跑赢了“一直拿着沪深300不动”，负数说明不如直接拿宽基。',
                    value: fmtPct(metrics.excess_return_pct),
                    sub: `沪深300同期 ${fmtPct(metrics.benchmark_return_pct)}`,
                    color: pctColor(metrics.excess_return_pct),
                  },
                  {
                    title: '最惨亏过（最大回撤）',
                    tip: '历史最高点往下跌的最大幅度，用来衡量拿在手里的心理承受压力。',
                    value: fmtPct(metrics.max_drawdown_pct),
                    sub: `沪深300最惨 ${fmtPct(metrics.benchmark_max_drawdown_pct)}`,
                    color: '#059669',
                  },
                  {
                    title: '性价比得分（夏普）',
                    tip: '衡量每承受 1 份波动能换来多少超额收益。一般 >1 算优秀，>1.5 算很稳。',
                    value: `${fmtNum(metrics.sharpe_ratio, 2)}`,
                    sub: `交易日上涨占比 ${metrics.daily_win_rate_pct}%`,
                    color: '#1D4ED8',
                  },
                  {
                    title: '一共换了几次仓',
                    tip: '换仓越勤，越容易在震荡市里“两边挨打”并多花手续费。',
                    value: `${metrics.switch_count} 次`,
                    sub:
                      mode === 'top2_defense'
                        ? `均拿 ${metrics.avg_hold_days} 天 · 避险 ${metrics.defense_days_pct}%`
                        : `平均每次拿 ${metrics.avg_hold_days} 天`,
                    color: '#0F172A',
                  },
                  {
                    title: '手续费总共花掉',
                    tip: '按模拟本金与当前 ETF 佣金档位（含单笔最低起收）在每次买卖时逐笔实扣。',
                    value:
                      metrics.total_cost_yuan != null
                        ? `¥${metrics.total_cost_yuan.toFixed(2)}`
                        : `${metrics.total_cost_pct.toFixed(2)}%`,
                    sub: `占${capitalWan}万本金 ${metrics.total_cost_pct.toFixed(2)}% · ${feeTier === 'vip' ? '万0.5(0.2起)' : '万3(5元起)'}`,
                    color: feeTier === 'vip' ? '#047857' : '#B45309',
                  },
                ].map((kpi) => (
                  <Col xs={12} sm={8} md={4} key={kpi.title}>
                    <div
                      style={{
                        background: '#FFFFFF',
                        border: '1px solid #E2E8F0',
                        borderRadius: 10,
                        padding: '10px 12px',
                        height: '100%',
                      }}
                    >
                      <Tooltip title={kpi.tip}>
                        <div style={{ fontSize: 11.5, color: '#64748B', cursor: 'help' }}>
                          {kpi.title} <QuestionCircleOutlined style={{ fontSize: 10.5, color: '#94A3B8' }} />
                        </div>
                      </Tooltip>
                      <div
                        className="financial-num"
                        style={{ fontSize: 19, fontWeight: 800, color: kpi.color, marginTop: 4, lineHeight: 1.2 }}
                      >
                        {kpi.value}
                      </div>
                      <div style={{ fontSize: 11.5, color: '#64748B', marginTop: 4 }}>{kpi.sub}</div>
                    </div>
                  </Col>
                ))}
              </Row>
            )}

            {/* 三线净值曲线 */}
            {curveOption && (
              <div style={{ marginBottom: 16 }}>
                <ReactEChart option={curveOption} style={{ height: 300 }} notMerge />
              </div>
            )}

            {/* 三种玩法横向对照表 */}
            <div style={{ marginTop: 8 }}>
              <Text strong style={{ fontSize: 13.5, color: '#0F172A', display: 'block', marginBottom: 8 }}>
                三种玩法同台比一比（同样看近 {lookbackDays} 天、扣完手续费后）
              </Text>
              <Table
                size="small"
                rowKey="mode"
                pagination={false}
                dataSource={data.mode_compare}
                scroll={{ x: 640 }}
                columns={[
                  {
                    title: '玩法',
                    dataIndex: 'mode',
                    key: 'mode',
                    render: (mk: string) => {
                      const info = PLAIN_MODE_INFO[mk];
                      return (
                        <Space size={6}>
                          <Text strong style={{ color: mk === mode ? '#1D4ED8' : '#0F172A' }}>
                            {info?.name || mk}
                          </Text>
                          {mk === mode && (
                            <Tag color="blue" bordered={false} style={{ fontSize: 11 }}>
                              正在看
                            </Tag>
                          )}
                        </Space>
                      );
                    },
                  },
                  {
                    title: '总收益',
                    dataIndex: 'total_return_pct',
                    key: 'total_return_pct',
                    align: 'right' as const,
                    render: (v: number) => (
                      <span className="financial-num" style={{ color: pctColor(v), fontWeight: 700 }}>
                        {fmtPct(v)}
                      </span>
                    ),
                  },
                  {
                    title: '比沪深300多赚',
                    dataIndex: 'excess_return_pct',
                    key: 'excess_return_pct',
                    align: 'right' as const,
                    render: (v: number) => (
                      <span className="financial-num" style={{ color: pctColor(v) }}>
                        {fmtPct(v)}
                      </span>
                    ),
                  },
                  {
                    title: '最惨亏过',
                    dataIndex: 'max_drawdown_pct',
                    key: 'max_drawdown_pct',
                    align: 'right' as const,
                    render: (v: number) => <span className="financial-num">{fmtPct(v)}</span>,
                  },
                  {
                    title: '性价比(夏普)',
                    dataIndex: 'sharpe_ratio',
                    key: 'sharpe_ratio',
                    align: 'right' as const,
                    render: (v: number) => <span className="financial-num" style={{ fontWeight: 700 }}>{fmtNum(v, 2)}</span>,
                  },
                  {
                    title: '换仓次数',
                    dataIndex: 'switch_count',
                    key: 'switch_count',
                    align: 'right' as const,
                    render: (v: number) => <span className="financial-num">{v} 次</span>,
                  },
                  {
                    title: '花掉手续费',
                    dataIndex: 'total_cost_pct',
                    key: 'total_cost_pct',
                    align: 'right' as const,
                    render: (v: number, r: any) => (
                      <span className="financial-num">
                        {r.total_cost_yuan != null ? `¥${Number(r.total_cost_yuan).toFixed(2)} (${v.toFixed(2)}%)` : `${v.toFixed(2)}%`}
                      </span>
                    ),
                  },
                ]}
              />
            </div>
          </Card>

          {/* 第四屏：防凑巧体检 + 最近换仓记录 */}
          <Row gutter={[16, 16]}>
            <Col xs={24} lg={11}>
              <Card
                style={{ borderRadius: 12, height: '100%', border: '1px solid #E2E8F0' }}
                bodyStyle={{ padding: '16px 18px' }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <Space size={6}>
                    <SafetyCertificateOutlined style={{ color: '#059669', fontSize: 17 }} />
                    <Text strong style={{ fontSize: 15, color: '#0F172A' }}>
                      防“凑巧蒙对”体检：换个天数还灵不灵？
                    </Text>
                  </Space>
                  {audit && (
                    <span
                      style={{
                        padding: '2px 10px',
                        borderRadius: 999,
                        fontSize: 12,
                        fontWeight: 700,
                        background: gradeUI.bg,
                        color: gradeUI.color,
                      }}
                    >
                      {gradeUI.label}
                    </span>
                  )}
                </div>

                <div style={{ fontSize: 12, color: '#64748B', marginBottom: 8, lineHeight: 1.5 }}>
                  很多软件只挑“刚好最赚钱的那一天数”给你看。这里把 10 天到 40 天全算一遍——柱子整体都稳才算真规律，只有一根特别高就要小心是凑巧。
                </div>

                {audit && (
                  <div
                    style={{
                      background: gradeUI.bg,
                      color: gradeUI.color,
                      borderRadius: 8,
                      padding: '8px 12px',
                      fontSize: 12.5,
                      marginBottom: 10,
                      lineHeight: 1.5,
                    }}
                  >
                    {audit.summary}
                  </div>
                )}

                {stabilityOption && <ReactEChart option={stabilityOption} style={{ height: 220 }} notMerge />}

                <div style={{ fontSize: 11.5, color: '#64748B', marginTop: 6 }}>
                  深蓝色柱为你当前选中的天数（{lookbackDays} 天）。
                </div>
              </Card>
            </Col>

            <Col xs={24} lg={13}>
              <Card
                style={{ borderRadius: 12, height: '100%', border: '1px solid #E2E8F0' }}
                bodyStyle={{ padding: '16px 18px' }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                  <Text strong style={{ fontSize: 15, color: '#0F172A' }}>
                    最近换仓记录（看看模型是怎么切换的）
                  </Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    最近 {data.backtest?.recent_switches?.length || 0} 次
                  </Text>
                </div>

                <Table
                  size="small"
                  rowKey={(r) => `${r.date}_${r.to_label}`}
                  pagination={{ pageSize: 6, size: 'small', hideOnSinglePage: true }}
                  columns={switchColumns}
                  dataSource={data.backtest?.recent_switches || []}
                  scroll={{ x: 520 }}
                />
              </Card>
            </Col>
          </Row>

          {/* 白话算法与合规声明 */}
          <Card
            size="small"
            style={{ borderRadius: 10, background: '#F8FAFC', border: '1px solid #E2E8F0' }}
            bodyStyle={{ padding: '10px 14px', fontSize: 12, color: '#64748B', lineHeight: 1.6 }}
          >
            <div>
              <b>热度是怎么算的：</b>
              把全市场 {data.asset_classes.length} 大类代表 ETF 放在一起横向打分——近 N 天涨幅占 50%，涨得稳不稳（扣除剧烈颠簸）占 30%，近 5 天短线气势占 12%，成交额有没有放量占 8%，最终折算成 0–100 分。
            </div>
            <div style={{ marginTop: 4 }}>{data.methodology.compliance_note}</div>
          </Card>
        </>
      )}
    </Space>
  );
};
