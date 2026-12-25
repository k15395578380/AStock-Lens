import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  InputNumber,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';
import {
  CalculatorOutlined,
  InfoCircleOutlined,
  ReloadOutlined,
} from '@ant-design/icons';

const { Text } = Typography;

export interface BseIpoCalculatorProps {
  bsePlan: any;
  aIpos: any[];
  budgetWan: number;
  onBudgetChange: (nextBudget: number) => void;
  onRecalcBackend?: (nextBudget: number) => void;
  calcLoading?: boolean;
  bsePlanColumns?: any[];
  compact?: boolean;
  isClientView?: boolean;
}

interface BseHistoryRow {
  code: string;
  name: string;
  applyDate: string;
  issuePrice: number;
  onlineSharesWan: number;
  applyUpperWan: number;
  onlineAmountYi: number;
  totalFrozenYi: number | null;
  threshold100Wan: number | null;
  lwrPct: number | null;
  firstDayPct: number | null;
  topCashWan: number;
  isUpcoming: boolean;
}

const round1 = (v: number) => Math.round(v * 10) / 10;
const round2 = (v: number) => Math.round(v * 100) / 100;

export const BseIpoCalculator: React.FC<BseIpoCalculatorProps> = ({
  bsePlan,
  aIpos,
  budgetWan,
  onBudgetChange,
  onRecalcBackend,
  calcLoading = false,
  bsePlanColumns,
  compact = false,
  isClientView = false,
}) => {
  // 从 ws.a_ipos 整理近期北交所真实申购数据表（对标券商 App「近期北交所新股市场申购数据」）
  const bseHistoryRows: BseHistoryRow[] = useMemo(() => {
    const upcomingCodes = new Set((bsePlan?.plans || []).map((p: any) => String(p.code || '')));
    const rows: BseHistoryRow[] = [];

    for (const it of aIpos || []) {
      if (it?.board !== '北交所') continue;
      const px = Number(it.issue_price);
      if (!Number.isFinite(px) || px <= 0) continue;

      const upperWanRaw = Number(it.apply_upper_wan_shares);
      const onlineRaw = Number(it.online_issue_wan_shares);
      const onlineWan =
        Number.isFinite(onlineRaw) && onlineRaw > 0
          ? onlineRaw
          : Number.isFinite(upperWanRaw) && upperWanRaw > 0
            ? upperWanRaw * 20
            : 0;
      if (onlineWan <= 0) continue;

      const applyUpperWan =
        Number.isFinite(upperWanRaw) && upperWanRaw > 0 ? upperWanRaw : onlineWan * 0.05;
      const onlineAmountYi = (px * onlineWan) / 10000;
      const topCashWan =
        Number(it.top_cash_wan) > 0 ? Number(it.top_cash_wan) : applyUpperWan * px;

      const lwrRaw = Number(it.online_lwr_pct);
      const lwrPct = Number.isFinite(lwrRaw) && lwrRaw > 0 ? lwrRaw : null;

      let totalFrozenYi: number | null =
        Number(it.actual_frozen_yi) > 0 ? Number(it.actual_frozen_yi) : null;
      if (totalFrozenYi === null && lwrPct && lwrPct > 0) {
        totalFrozenYi = (onlineAmountYi / lwrPct) * 100;
      }

      let threshold100Wan: number | null =
        Number(it.est_100share_cash_wan) > 0 ? Number(it.est_100share_cash_wan) : null;
      if (threshold100Wan === null && totalFrozenYi && totalFrozenYi > 0) {
        threshold100Wan = (totalFrozenYi * 100) / onlineWan;
      } else if (threshold100Wan === null && lwrPct && lwrPct > 0) {
        threshold100Wan = px / lwrPct;
      }

      const firstDayPct =
        it.first_day_pct !== null && it.first_day_pct !== undefined && Number.isFinite(Number(it.first_day_pct))
          ? round2(Number(it.first_day_pct))
          : null;

      rows.push({
        code: String(it.code || ''),
        name: String(it.name || ''),
        applyDate: String(it.apply_date || ''),
        issuePrice: round2(px),
        onlineSharesWan: round2(onlineWan),
        applyUpperWan: round2(applyUpperWan),
        onlineAmountYi: round2(onlineAmountYi),
        totalFrozenYi: totalFrozenYi !== null ? Math.round(totalFrozenYi) : null,
        threshold100Wan: threshold100Wan !== null ? round2(threshold100Wan) : null,
        lwrPct: lwrPct !== null ? round2(lwrPct) : totalFrozenYi ? round2((onlineAmountYi / totalFrozenYi) * 100) : null,
        firstDayPct,
        topCashWan: round1(topCashWan),
        isUpcoming: upcomingCodes.has(String(it.code || '')),
      });
    }

    return rows;
  }, [aIpos, bsePlan?.plans]);

  // 近 5 只已申购北交新股总申购金额均值 & 中位数（亿元）
  const recent5Stats = useMemo(() => {
    const valid = bseHistoryRows
      .filter((r) => !r.isUpcoming && r.totalFrozenYi !== null && r.totalFrozenYi > 0)
      .slice(0, 5);
    const nums = valid.map((r) => Number(r.totalFrozenYi));
    if (nums.length === 0) {
      const fallback = Number(bsePlan?.benchmark_total_frozen_yi);
      const val = Number.isFinite(fallback) && fallback > 0 ? Math.round(fallback) : 10000;
      return { count: 0, avgYi: val, medianYi: val };
    }
    const avgYi = round2(nums.reduce((a, b) => a + b, 0) / nums.length);
    const sorted = [...nums].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    const medianYi =
      sorted.length % 2 === 1 ? sorted[mid] : round2((sorted[mid - 1] + sorted[mid]) / 2);
    return { count: nums.length, avgYi, medianYi };
  }, [bseHistoryRows, bsePlan?.benchmark_total_frozen_yi]);

  const refFirstDayPct = useMemo(() => {
    const v = Number(bsePlan?.ref_first_day_pct);
    return Number.isFinite(v) && v > 0 ? round1(v) : 65;
  }, [bsePlan?.ref_first_day_pct]);

  // 表单状态
  const [selectedCode, setSelectedCode] = useState<string>('');
  const [issuePrice, setIssuePrice] = useState<number>(12.0);
  const [onlineSharesWan, setOnlineSharesWan] = useState<number>(1500);
  const [applyUpperWan, setApplyUpperWan] = useState<number>(75);
  const [estTotalFrozenYi, setEstTotalFrozenYi] = useState<number>(10000);

  const loadRowIntoForm = (row: BseHistoryRow) => {
    setSelectedCode(row.code);
    setIssuePrice(row.issuePrice);
    setOnlineSharesWan(row.onlineSharesWan);
    setApplyUpperWan(row.applyUpperWan);
    setEstTotalFrozenYi(row.totalFrozenYi ?? Math.round(recent5Stats.medianYi));
  };

  // 初始化默认选中：优先待申购；若无待申购，优先选近期第一只“非极端小盘顶格封顶”的常规新股，避免默认满屏0
  useEffect(() => {
    if (selectedCode || bseHistoryRows.length === 0) return;
    const upcomingRow = bseHistoryRows.find((r) => r.isUpcoming);
    if (upcomingRow) {
      loadRowIntoForm(upcomingRow);
      return;
    }
    const normalRow = bseHistoryRows.find(
      (r) =>
        r.threshold100Wan !== null &&
        r.threshold100Wan <= r.topCashWan &&
        r.totalFrozenYi !== null,
    );
    loadRowIntoForm(normalRow || bseHistoryRows[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bseHistoryRows]);

  const handleReset = () => {
    setSelectedCode('');
    setIssuePrice(12.0);
    setOnlineSharesWan(1800);
    setApplyUpperWan(90);
    setEstTotalFrozenYi(Math.round(recent5Stats.medianYi));
  };

  const handleBudgetPreset = (val: number) => {
    onBudgetChange(val);
    if (onRecalcBackend && (bsePlan?.plans || []).length > 0) {
      onRecalcBackend(val);
    }
  };

  // 白盒实时计算（全大白话口径）
  const result = useMemo(() => {
    const px = Math.max(0.01, Number(issuePrice || 0));
    const onlineWan = Math.max(1, Number(onlineSharesWan || 0));
    const upperWan = Math.max(0.1, Number(applyUpperWan || onlineWan * 0.05));
    const frozenYi = Math.max(10, Number(estTotalFrozenYi || 0));
    const myWan = Math.max(1, Number(budgetWan || 100));

    const onlineAmountYi = (px * onlineWan) / 10000;
    const topCashWan = upperWan * px;
    const lwrPct = Math.min(100, (onlineAmountYi / frozenYi) * 100);
    // 每手（100股）所需申购资金（万元）
    const perHandWan = (frozenYi * 100) / onlineWan;
    const isCappedByTop = perHandWan > topCashWan;

    const effectiveWan = Math.min(myWan, topCashWan);
    const exactHands = perHandWan > 0 ? effectiveWan / perHandWan : 0;
    const guaranteedHands = isCappedByTop ? 0 : Math.floor(exactHands);
    const remRatio = exactHands - guaranteedHands;

    let statusColor: 'green' | 'gold' | 'volcano' = 'green';
    let headline = '';
    let subline = '';

    if (isCappedByTop) {
      statusColor = 'volcano';
      headline = `这只盘子太小，单人最多买 ${round1(topCashWan)} 万`;
      subline = `按 ${frozenYi} 亿总申购算，稳中 1 手要 ${round1(perHandWan)} 万，已超过个人上限；全市场都会顶格去抢余股，你的 ${myWan} 万大概率抢不到。`;
    } else if (guaranteedHands >= 1) {
      statusColor = 'green';
      const nextNeed = round1((guaranteedHands + 1) * perHandWan - effectiveWan);
      headline =
        remRatio >= 0.55
          ? `稳中 ${guaranteedHands} 手（${guaranteedHands * 100}股），有机会多抢 1 手`
          : `预计稳中 ${guaranteedHands} 手（${guaranteedHands * 100}股）`;
      subline =
        myWan > topCashWan
          ? `你的预算超过了单人上限 ${round1(topCashWan)} 万，已按顶格测算；多出资金可直接买国债逆回购。`
          : `离稳中 ${guaranteedHands + 1} 手还差约 ${nextNeed} 万。`;
    } else {
      const shortfall = round1(perHandWan - effectiveWan);
      if (remRatio >= 0.65) {
        statusColor = 'gold';
        headline = `差约 ${shortfall} 万稳中 1 手，可排队碰运气抢余股`;
        subline = `你已达到 1 手门槛的 ${Math.round(remRatio * 100)}%，资金排位靠前；若想稳拿 100 股，建议补足到约 ${Math.ceil(perHandWan)} 万。`;
      } else {
        statusColor = 'volcano';
        headline = `资金还不够稳中 1 手（差约 ${shortfall} 万）`;
        subline = `当前预算仅为 1 手门槛（${round1(perHandWan)} 万）的 ${Math.round(remRatio * 100)}%，建议留作国债逆回购或等门槛更低的大盘新股。`;
      }
    }

    const perHandProfitYuan = Math.round(100 * px * (refFirstDayPct / 100));
    const myEstProfitYuan = guaranteedHands * perHandProfitYuan;

    return {
      onlineAmountYi: round2(onlineAmountYi),
      topCashWan: round1(topCashWan),
      lwrPct: round2(lwrPct),
      perHandWan: round2(perHandWan),
      isCappedByTop,
      guaranteedHands,
      statusColor,
      headline,
      subline,
      perHandProfitYuan,
      myEstProfitYuan,
    };
  }, [issuePrice, onlineSharesWan, applyUpperWan, estTotalFrozenYi, budgetWan, refFirstDayPct]);

  const upcomingPlans: any[] = bsePlan?.plans || [];
  const hasUpcoming = upcomingPlans.length > 0;

  const historyColumns = [
    {
      title: '证券简称 / 申购日',
      key: 'name',
      width: 145,
      render: (_: any, r: BseHistoryRow) => (
        <div>
          <Space size={4}>
            <b>{r.name}</b>
            {r.code === selectedCode && (
              <Tag color="blue" style={{ marginInlineEnd: 0, fontSize: 10 }}>
                测算中
              </Tag>
            )}
          </Space>
          <div style={{ fontSize: 11.5, color: '#64748B' }}>{r.applyDate || r.code}</div>
        </div>
      ),
    },
    {
      title: '总申购金额(亿)',
      dataIndex: 'totalFrozenYi',
      key: 'totalFrozenYi',
      width: 115,
      render: (v: number | null) =>
        v !== null ? <b style={{ color: '#DC2626' }}>{v.toLocaleString()}</b> : <Text type="secondary">待公布</Text>,
    },
    {
      title: '网上发行(亿)',
      dataIndex: 'onlineAmountYi',
      key: 'onlineAmountYi',
      width: 100,
      render: (v: number) => `${v}`,
    },
    {
      title: '一手中签门槛(万)',
      dataIndex: 'threshold100Wan',
      key: 'threshold100Wan',
      width: 130,
      render: (v: number | null, r: BseHistoryRow) =>
        v !== null ? (
          <span>
            <b>{v}</b>
            {v > r.topCashWan && (
              <Tag color="volcano" bordered={false} style={{ marginLeft: 4, fontSize: 10 }}>
                顶格局
              </Tag>
            )}
          </span>
        ) : (
          '--'
        ),
    },
    {
      title: '获配比例',
      dataIndex: 'lwrPct',
      key: 'lwrPct',
      width: 85,
      render: (v: number | null) => (v !== null ? `${v}%` : '--'),
    },
    {
      title: '首日涨跌',
      dataIndex: 'firstDayPct',
      key: 'firstDayPct',
      width: 85,
      render: (v: number | null) =>
        v !== null ? (
          <b style={{ color: v >= 0 ? '#DC2626' : '#15803D' }}>
            {v >= 0 ? '+' : ''}
            {v}%
          </b>
        ) : (
          <Text type="secondary">待上市</Text>
        ),
    },
    {
      title: '操作',
      key: 'pick',
      width: 86,
      render: (_: any, r: BseHistoryRow) => (
        <Button
          size="small"
          type={r.code === selectedCode ? 'primary' : 'link'}
          ghost={r.code === selectedCode}
          style={r.code === selectedCode ? undefined : { padding: 0 }}
          onClick={() => loadRowIntoForm(r)}
        >
          {r.code === selectedCode ? '已代入' : '代入计算'}
        </Button>
      ),
    },
  ];

  const cardTitle = isClientView ? '北交所新股中签计算器' : '北交所新股中签计算器（对标券商实盘口径）';

  return (
    <Card
      size="small"
      title={
        <Space>
          <CalculatorOutlined style={{ color: '#1D4ED8' }} />
          <span>{cardTitle}</span>
        </Space>
      }
      extra={
        <Space wrap size={6}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            我的资金(万)：
          </Text>
          <InputNumber
            size="small"
            min={1}
            max={20000}
            step={50}
            value={budgetWan}
            onChange={(v) => onBudgetChange(Number(v || 100))}
            style={{ width: 88 }}
          />
          {[100, 300, 500, 1000].map((preset) => (
            <Button
              key={preset}
              size="small"
              type={budgetWan === preset ? 'primary' : 'default'}
              ghost={budgetWan === preset}
              loading={calcLoading && budgetWan === preset}
              onClick={() => handleBudgetPreset(preset)}
            >
              {preset}万
            </Button>
          ))}
        </Space>
      }
    >
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        {/* 1. 有待申购北交新股时，优先展示实盘排期与撞车预警 */}
        {hasUpcoming && (
          <Space direction="vertical" size={8} style={{ width: '100%' }}>
            {(bsePlan?.clash_warnings || []).map((w: string, idx: number) => (
              <Alert key={idx} type="warning" showIcon message={w} />
            ))}
            {bsePlanColumns && (
              <Table
                rowKey="code"
                size="small"
                pagination={false}
                scroll={{ x: compact ? 920 : 1020 }}
                columns={bsePlanColumns}
                dataSource={upcomingPlans}
              />
            )}
          </Space>
        )}

        {/* 2. 极简计算器表单区（对齐券商 App 字段） */}
        <div
          style={{
            padding: '12px 14px',
            borderRadius: 8,
            background: '#F8FAFC',
            border: '1px solid #E2E8F0',
          }}
        >
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 8,
              marginBottom: 10,
            }}
          >
            <Space wrap size={8}>
              <Text strong style={{ fontSize: 13 }}>
                选择参考新股：
              </Text>
              <Select
                size="small"
                value={selectedCode || undefined}
                onChange={(code) => {
                  const found = bseHistoryRows.find((r) => r.code === code);
                  if (found) loadRowIntoForm(found);
                }}
                style={{ minWidth: 220 }}
                placeholder="暂无待申购新股，可选近期新股模拟"
                options={bseHistoryRows.slice(0, 10).map((r) => ({
                  value: r.code,
                  label: `${r.name}（${r.code}）${r.isUpcoming ? ' · 待申购' : ''}`,
                }))}
              />
            </Space>
            <Button size="small" icon={<ReloadOutlined />} onClick={handleReset}>
              重置默认
            </Button>
          </div>

          <Row gutter={[10, 10]}>
            <Col xs={12} sm={6}>
              <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>发行价格（元）</div>
              <InputNumber
                size="small"
                min={0.5}
                max={300}
                step={0.5}
                value={issuePrice}
                onChange={(v) => setIssuePrice(Number(v || 10))}
                style={{ width: '100%' }}
              />
            </Col>
            <Col xs={12} sm={6}>
              <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>网上发行总量（万股）</div>
              <InputNumber
                size="small"
                min={10}
                max={50000}
                step={100}
                value={onlineSharesWan}
                onChange={(v) => {
                  const next = Number(v || 1000);
                  setOnlineSharesWan(next);
                  setApplyUpperWan(round2(next * 0.05));
                }}
                style={{ width: '100%' }}
              />
            </Col>
            <Col xs={12} sm={6}>
              <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>单户申购上限（万股）</div>
              <InputNumber
                size="small"
                min={0.5}
                max={5000}
                step={5}
                value={applyUpperWan}
                onChange={(v) => setApplyUpperWan(Number(v || 50))}
                style={{ width: '100%' }}
              />
            </Col>
            <Col xs={12} sm={6}>
              <div style={{ fontSize: 11.5, color: '#64748B', marginBottom: 3 }}>
                预估市场总申购金额（亿）
              </div>
              <InputNumber
                size="small"
                min={100}
                max={30000}
                step={500}
                value={estTotalFrozenYi}
                onChange={(v) => setEstTotalFrozenYi(Number(v || 10000))}
                style={{ width: '100%' }}
              />
            </Col>
          </Row>

          {/* 快捷填入近5只均值 / 中位数 */}
          <div
            style={{
              marginTop: 8,
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: 6,
              fontSize: 11.5,
              color: '#64748B',
            }}
          >
            <span>快捷填入总申购金额：</span>
            <Button
              size="small"
              style={{ fontSize: 11.5, height: 22, padding: '0 8px' }}
              onClick={() => setEstTotalFrozenYi(Math.round(recent5Stats.avgYi))}
            >
              近5只均值 {recent5Stats.avgYi} 亿
            </Button>
            <Button
              size="small"
              style={{ fontSize: 11.5, height: 22, padding: '0 8px' }}
              onClick={() => setEstTotalFrozenYi(Math.round(recent5Stats.medianYi))}
            >
              近5只中位数 {recent5Stats.medianYi} 亿
            </Button>
          </div>
        </div>

        {/* 3. 核心结论区（大白话两栏，一眼看懂） */}
        <Row gutter={[12, 12]}>
          <Col xs={24} md={10}>
            <div
              style={{
                padding: '12px 14px',
                borderRadius: 8,
                border: '1px solid #FECACA',
                background: '#FEF2F2',
                height: '100%',
              }}
            >
              <div style={{ fontSize: 12, color: '#7F1D1D' }}>每手（100股）理论需备资金</div>
              <div style={{ fontSize: 24, fontWeight: 700, color: '#DC2626', marginTop: 4 }}>
                {result.perHandWan.toLocaleString()} 万元
              </div>
              <div style={{ fontSize: 11.5, color: '#64748B', marginTop: 4 }}>
                网上发行约 {result.onlineAmountYi} 亿 · 获配比例约 {result.lwrPct}% · 单户顶格约{' '}
                {result.topCashWan} 万
              </div>
            </div>
          </Col>

          <Col xs={24} md={14}>
            <div
              style={{
                padding: '12px 14px',
                borderRadius: 8,
                border: '1px solid #BFDBFE',
                background: '#F8FBFF',
                height: '100%',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <span style={{ fontSize: 12, color: '#1E3A8A' }}>
                  按你的资金（<b>{budgetWan} 万</b>）测算：
                </span>
                <Tag color={result.statusColor} style={{ marginInlineEnd: 0, fontWeight: 600 }}>
                  {result.guaranteedHands > 0
                    ? `预计稳中 ${result.guaranteedHands} 手`
                    : result.isCappedByTop
                      ? '小盘顶格局'
                      : '暂不够 1 手'}
                </Tag>
              </div>
              <div style={{ fontSize: 14, fontWeight: 700, color: '#0F172A', marginTop: 4 }}>
                {result.headline}
              </div>
              <div style={{ fontSize: 12, color: '#475569', marginTop: 4, lineHeight: 1.5 }}>
                {result.subline}
              </div>
              <div style={{ fontSize: 11.5, color: '#1D4ED8', marginTop: 6 }}>
                <InfoCircleOutlined style={{ marginRight: 4 }} />
                按近期北交首日中位涨幅 +{refFirstDayPct}% 估，每手参考盈利约 ¥
                {result.perHandProfitYuan.toLocaleString()}
                {result.myEstProfitYuan > 0
                  ? `（你预计约 ¥${result.myEstProfitYuan.toLocaleString()}）`
                  : ''}
                ；未中签资金 T+2 早间解冻后可无缝衔接国债逆回购。
              </div>
            </div>
          </Col>
        </Row>

        {/* 4. 近期北交所新股市场申购数据参考表（对标券商 App 底部表格） */}
        <div>
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: 6,
              gap: 6,
            }}
          >
            <Text strong style={{ fontSize: 13 }}>
              近期北交所新股市场申购数据（点击可一键代入测算）
            </Text>
            <Space size={12} style={{ fontSize: 12 }}>
              <span>
                近5只总申购均值：<b style={{ color: '#DC2626' }}>{recent5Stats.avgYi} 亿</b>
              </span>
              <span>
                中位数：<b style={{ color: '#DC2626' }}>{recent5Stats.medianYi} 亿</b>
              </span>
            </Space>
          </div>
          <Table
            rowKey="code"
            size="small"
            pagination={false}
            scroll={{ x: 720 }}
            columns={historyColumns}
            dataSource={bseHistoryRows.slice(0, compact ? 5 : 8)}
          />
        </div>

        <Text type="secondary" style={{ fontSize: 11.5 }}>
          说明：本工具基于公开数据按比例配售公式估算（每手资金 = 预估总申购金额 ÷ 网上发行总量 × 100股），实际中签结果受最终总申购资金量与余股分配顺序影响，请以账户实际中签结果为准。
        </Text>
      </Space>
    </Card>
  );
};
