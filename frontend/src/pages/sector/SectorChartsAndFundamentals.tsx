import React from 'react';
import { Card, Col, Row, Statistic, Table, Tabs, Tag, Tooltip, Typography } from 'antd';
import ReactEChart from '../../components/ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, fmtNum, fmtPct, pctColor } from '../../api';
import { StockHoverMiniChart } from '../../components/StockHoverMiniChart';

const { Text } = Typography;

interface SectorChartsAndFundamentalsProps {
  data: any;
  onSelectSubIndustry?: (indName: string) => void;
}

const METRIC_ROWS: Array<{
  key: string;
  label: string;
  tip: string;
  isPct?: boolean;
  digits?: number;
  suffix?: string;
  source: 'root' | 'fin';
}> = [
  { key: 'period_return_pct', label: '区间累计涨跌幅', tip: '所选区间等权复利净值涨跌幅', isPct: true, source: 'root' },
  { key: 'excess_vs_hs300_pct', label: '相对沪深300超额', tip: '区间涨跌幅减去同期沪深300涨跌幅', isPct: true, source: 'root' },
  { key: 'today_avg_pct', label: '今日平均涨跌幅', tip: '成分股当日涨跌幅均值', isPct: true, source: 'root' },
  { key: 'total_amount_yi', label: '今日总成交额', tip: '成分股今日累计成交额合计', digits: 1, suffix: ' 亿', source: 'root' },
  { key: 'avg_turnover', label: '今日平均换手率', tip: '反映资金交易拥挤度与活跃度', digits: 2, suffix: '%', source: 'root' },
  { key: 'median_pe', label: '市盈率 PE(TTM) 中位数', tip: '剔除亏损股后的滚动市盈率中位数', digits: 1, suffix: 'x', source: 'fin' },
  { key: 'median_fwd_pe', label: '一致预期动态 PE 中位数', tip: '现价 / 当年机构一致预期EPS均值', digits: 1, suffix: 'x', source: 'fin' },
  { key: 'median_pb', label: '市净率 PB 中位数', tip: '成分股市净率中位数', digits: 2, suffix: 'x', source: 'fin' },
  { key: 'median_rev_yoy', label: '最新季报营收同比(中位)', tip: '同花顺最新报告期营业总收入同比增长率', isPct: true, digits: 1, source: 'fin' },
  { key: 'median_profit_yoy', label: '最新季报归母净利同比', tip: '同花顺最新报告期归母净利润同比增长率', isPct: true, digits: 1, source: 'fin' },
  { key: 'median_fwd_eps_growth', label: '机构一致预期次年EPS增速', tip: '同花顺券商研报次年 vs 当年预期EPS增长率', isPct: true, digits: 1, source: 'fin' },
  { key: 'median_gross_margin', label: '销售毛利率(中位)', tip: '最新报告期销售毛利率（银行股免填）', digits: 1, suffix: '%', source: 'fin' },
  { key: 'median_roe', label: '净资产收益率 ROE(中位)', tip: '最新报告期净资产收益率中位数', digits: 1, suffix: '%', source: 'fin' },
];

export const SectorChartsAndFundamentals: React.FC<SectorChartsAndFundamentalsProps> = ({
  data,
  onSelectSubIndustry,
}) => {
  const mode = data?.mode || 'pk';
  const baskets: any[] = data?.baskets || [];
  const chart = data?.chart || {};
  const dates: string[] = chart.dates || [];
  const series: any[] = chart.series || [];
  const bench = chart.benchmark || {};
  const scissors = chart.scissors;
  const cap = data?.capital || {};

  const echartsOption = React.useMemo(() => {
    const lineSeries: any[] = series.map((s: any) => ({
      name: s.name,
      type: 'line',
      xAxisIndex: 0,
      yAxisIndex: 0,
      smooth: true,
      showSymbol: false,
      lineStyle: { width: 2.6, color: s.color },
      itemStyle: { color: s.color },
      data: s.data || [],
    }));
    if (bench?.data?.length) {
      lineSeries.push({
        name: bench.name || '沪深300',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 1.6, type: 'dashed', color: '#94a3b8' },
        itemStyle: { color: '#94a3b8' },
        data: bench.data,
      });
    }
    if (scissors?.data?.length) {
      lineSeries.push({
        name: scissors.label || '剪刀差/超额',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        barMaxWidth: 10,
        itemStyle: {
          color: (p: any) => ((p.value ?? 0) >= 0 ? 'rgba(201,42,42,0.68)' : 'rgba(24,121,78,0.68)'),
        },
        data: scissors.data,
      });
    }
    return {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        valueFormatter: (v: any) => (typeof v === 'number' ? `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` : '--'),
      },
      legend: { top: 0, textStyle: { fontSize: 12 } },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      grid: [
        { left: 48, right: 20, top: 34, height: '54%' },
        { left: 48, right: 20, top: '73%', height: '19%' },
      ],
      xAxis: [
        { type: 'category', data: dates, boundaryGap: false, axisLabel: { show: false } },
        { type: 'category', gridIndex: 1, data: dates, boundaryGap: true, axisLabel: { fontSize: 11, color: '#64748b' } },
      ],
      yAxis: [
        {
          type: 'value',
          axisLabel: { formatter: '{value}%', fontSize: 11 },
          splitLine: { lineStyle: { type: 'dashed', color: '#f1f5f9' } },
        },
        {
          type: 'value',
          gridIndex: 1,
          splitNumber: 2,
          axisLabel: { formatter: '{value}%', fontSize: 10, color: '#64748b' },
          splitLine: { lineStyle: { type: 'dashed', color: '#f1f5f9' } },
        },
      ],
      series: lineSeries,
    };
  }, [dates, series, bench, scissors]);

  const matrixData = METRIC_ROWS.map((row) => {
    const rec: any = { key: row.key, metric: row.label, tip: row.tip, rowCfg: row };
    baskets.forEach((b) => {
      rec[b.key] = row.source === 'fin' ? b.fundamentals?.[row.key] : b[row.key];
    });
    return rec;
  });

  const matrixCols: any[] = [
    {
      title: '对比维度（中位数口径）',
      dataIndex: 'metric',
      key: 'metric',
      width: 190,
      render: (txt: string, rec: any) => (
        <Tooltip title={rec.tip}>
          <Text strong style={{ fontSize: 12.5 }}>{txt}</Text>
        </Tooltip>
      ),
    },
    ...baskets.map((b) => ({
      title: (
        <span>
          <span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: 4, background: b.color, marginRight: 6 }} />
          <b>{b.name}</b>
        </span>
      ),
      dataIndex: b.key,
      key: b.key,
      align: 'right' as const,
      render: (val: number | null | undefined, rec: any) => {
        const cfg = rec.rowCfg;
        if (val === null || val === undefined) return <Text type="secondary">--</Text>;
        if (cfg.isPct) {
          return <span style={{ color: pctColor(val), fontWeight: 700 }}>{fmtPct(val, cfg.digits ?? 2)}</span>;
        }
        return <span style={{ fontWeight: 600 }}>{fmtNum(val, cfg.digits ?? 2, cfg.suffix || '')}</span>;
      },
    })),
  ];

  const stockCols: any[] = [
    {
      title: '标的（悬停分时）',
      dataIndex: 'name',
      key: 'name',
      width: 150,
      fixed: 'left' as const,
      render: (_: any, r: any) => (
        <StockHoverMiniChart code={r.code} name={r.name}>
          <span>
            <b>{r.name}</b> <Text type="secondary" style={{ fontSize: 11 }}>{r.code}</Text>
          </span>
        </StockHoverMiniChart>
      ),
    },
    { title: '现价', dataIndex: 'price', key: 'price', align: 'right', width: 78, render: (v: any) => fmtNum(v, 2) },
    {
      title: '今日',
      dataIndex: 'pct',
      key: 'pct',
      align: 'right',
      width: 82,
      sorter: (a: any, b: any) => (a.pct ?? -999) - (b.pct ?? -999),
      render: (v: any) => <span style={{ color: pctColor(v), fontWeight: 700 }}>{fmtPct(v)}</span>,
    },
    {
      title: data?.period_label || '区间',
      dataIndex: 'period_pct',
      key: 'period_pct',
      align: 'right',
      width: 92,
      sorter: (a: any, b: any) => (a.period_pct ?? -999) - (b.period_pct ?? -999),
      render: (v: any) => <span style={{ color: pctColor(v), fontWeight: 600 }}>{fmtPct(v)}</span>,
    },
    { title: '成交(亿)', dataIndex: 'amount_yi', key: 'amount_yi', align: 'right', width: 84, render: (v: any) => fmtNum(v, 1) },
    { title: '市值(亿)', dataIndex: 'mkt_cap_yi', key: 'mkt_cap_yi', align: 'right', width: 88, render: (v: any) => fmtNum(v, 0) },
    { title: 'PE(TTM)', dataIndex: 'pe', key: 'pe', align: 'right', width: 82, render: (v: any) => (v && v > 0 ? fmtNum(v, 1, 'x') : '--') },
    { title: 'PB', dataIndex: 'pb', key: 'pb', align: 'right', width: 70, render: (v: any) => (v && v > 0 ? fmtNum(v, 2, 'x') : '--') },
    {
      title: '营收同比',
      dataIndex: 'rev_yoy',
      key: 'rev_yoy',
      align: 'right',
      width: 88,
      render: (v: any) => <span style={{ color: pctColor(v) }}>{fmtPct(v, 1)}</span>,
    },
    {
      title: '净利同比',
      dataIndex: 'profit_yoy',
      key: 'profit_yoy',
      align: 'right',
      width: 92,
      render: (v: any) => <span style={{ color: pctColor(v), fontWeight: 600 }}>{fmtPct(v, 1)}</span>,
    },
    {
      title: '预期EPS增速',
      dataIndex: 'fwd_eps_growth',
      key: 'fwd_eps_growth',
      align: 'right',
      width: 102,
      render: (v: any) => <span style={{ color: pctColor(v) }}>{fmtPct(v, 1)}</span>,
    },
    { title: '毛利率', dataIndex: 'gross_margin', key: 'gross_margin', align: 'right', width: 78, render: (v: any) => fmtNum(v, 1, '%') },
    { title: 'ROE', dataIndex: 'roe', key: 'roe', align: 'right', width: 74, render: (v: any) => fmtNum(v, 1, '%') },
  ];

  return (
    <>
      {mode === 'industry' ? (
        <Card size="small">
          <Row gutter={[16, 12]}>
            <Col xs={12} sm={6}>
              <Statistic
                title={`今日涨跌（涨 ${cap.up_count ?? 0} / 跌 ${cap.down_count ?? 0}）`}
                value={fmtPct(cap.today_pct)}
                valueStyle={{ color: pctColor(cap.today_pct), fontSize: 20, fontWeight: 700 }}
              />
            </Col>
            <Col xs={12} sm={6}>
              <Statistic
                title="板块成交额 & 拥挤度占比"
                value={`${fmtNum(cap.amount_yi, 1)} 亿`}
                suffix={<Text type="secondary" style={{ fontSize: 12 }}>({fmtNum(cap.crowding_pct, 2)}%)</Text>}
                valueStyle={{ fontSize: 20, fontWeight: 700 }}
              />
            </Col>
            <Col xs={12} sm={6}>
              <Statistic
                title="同花顺主力净流入"
                value={cap.net_inflow_yi !== null && cap.net_inflow_yi !== undefined ? `${cap.net_inflow_yi >= 0 ? '+' : ''}${cap.net_inflow_yi} 亿` : '--'}
                valueStyle={{
                  color: cap.net_inflow_yi >= 0 ? A_UP_COLOR : A_DOWN_COLOR,
                  fontSize: 20,
                  fontWeight: 700,
                }}
              />
            </Col>
            <Col xs={12} sm={6}>
              <Statistic
                title={`${data?.period_label || '区间'}累计（超额 Alpha）`}
                value={fmtPct(baskets[0]?.period_return_pct)}
                suffix={
                  <Tag color={(baskets[0]?.excess_vs_hs300_pct ?? 0) >= 0 ? 'red' : 'green'} style={{ marginLeft: 6 }}>
                    Alpha {fmtPct(baskets[0]?.excess_vs_hs300_pct)}
                  </Tag>
                }
                valueStyle={{ color: pctColor(baskets[0]?.period_return_pct), fontSize: 20, fontWeight: 700 }}
              />
            </Col>
          </Row>
          {(cap.sub_industries || []).length > 1 && (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px dashed #e2e8f0' }}>
              <Text type="secondary" style={{ fontSize: 12, marginRight: 8 }}>细分二级板块穿透（点击下钻）：</Text>
              {(cap.sub_industries || []).map((sub: any) => (
                <Tag
                  key={sub.name}
                  color={(sub.pct ?? 0) >= 0 ? 'red' : 'green'}
                  style={{ cursor: 'pointer', marginBottom: 4 }}
                  onClick={() => onSelectSubIndustry?.(sub.name)}
                >
                  {sub.name} {fmtPct(sub.pct)}｜净流 {sub.net_inflow_yi >= 0 ? '+' : ''}{sub.net_inflow_yi}亿
                </Tag>
              ))}
            </div>
          )}
        </Card>
      ) : (
        <Row gutter={[12, 12]}>
          {baskets.map((b) => (
            <Col xs={24} md={Math.floor(24 / Math.max(2, baskets.length))} key={b.key}>
              <Card size="small" style={{ borderTop: `3px solid ${b.color}` }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <Text strong style={{ fontSize: 14.5 }}>{b.name}</Text>
                  <Tag color={(b.today_avg_pct ?? 0) >= 0 ? 'red' : 'green'}>今日 {fmtPct(b.today_avg_pct)}</Tag>
                </div>
                <div style={{ fontSize: 11.5, color: '#64748b', marginTop: 2 }}>{b.desc || `${b.stock_count} 只成分股`}</div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginTop: 8 }}>
                  <div>
                    <Text type="secondary" style={{ fontSize: 11.5 }}>{data?.period_label}</Text>
                    <div style={{ fontSize: 21, fontWeight: 800, color: pctColor(b.period_return_pct) }}>
                      {fmtPct(b.period_return_pct)}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', fontSize: 12 }}>
                    <div>超额：<b style={{ color: pctColor(b.excess_vs_hs300_pct) }}>{fmtPct(b.excess_vs_hs300_pct)}</b></div>
                    <div style={{ color: '#64748b' }}>PE {b.fundamentals?.median_pe ?? '--'}x｜成交 {b.total_amount_yi ?? '--'}亿</div>
                  </div>
                </div>
                <div style={{ fontSize: 11.5, color: '#475569', marginTop: 6, borderTop: '1px dashed #f1f5f9', paddingTop: 5 }}>
                  前排领涨：{b.leader_text}（涨 {b.up_count}/跌 {b.down_count}）
                </div>
              </Card>
            </Col>
          ))}
        </Row>
      )}

      <Card
        size="small"
        title={`📈 ${data?.period_label || '区间'}归一化走势对比 & ${scissors?.label || '相对强弱剪刀差'}`}
        extra={
          scissors && (
            <Tag color={(scissors.latest_spread_pct ?? 0) >= 0 ? 'red' : 'green'}>
              最新差值 {fmtPct(scissors.latest_spread_pct)}
            </Tag>
          )
        }
      >
        <ReactEChart option={echartsOption} style={{ height: 330 }} notMerge />
      </Card>

      <Card size="small" title="🧬 基本面与交易热度横向对比（中位数口径 · 同花顺财报 + 一致预期）">
        <Table
          size="small"
          pagination={false}
          columns={matrixCols}
          dataSource={matrixData}
          rowKey="key"
          bordered
        />
      </Card>

      <Card size="small" title="📋 核心成分股基本面与区间表现明细（悬停看分时）">
        <Tabs
          size="small"
          items={baskets.map((b) => ({
            key: b.key,
            label: `${b.name} (${(b.stocks || []).length})`,
            children: (
              <Table
                size="small"
                pagination={false}
                scroll={{ x: 1080 }}
                columns={stockCols}
                dataSource={b.stocks || []}
                rowKey="code"
              />
            ),
          }))}
        />
      </Card>
    </>
  );
};
