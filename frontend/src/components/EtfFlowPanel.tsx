import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Radio,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Tag,
  message,
} from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import ReactEChart from './ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, fmtPct, pctColor } from '../api';
import { StockHoverMiniChart } from './StockHoverMiniChart';

const DEFAULT_ETF_OPTIONS = [
  { value: '510300', label: '510300 华泰柏瑞沪深300ETF' },
  { value: '510310', label: '510310 易方达沪深300ETF' },
  { value: '510330', label: '510330 华夏沪深300ETF' },
  { value: '510050', label: '510050 华夏上证50ETF' },
  { value: '510500', label: '510500 南方中证500ETF' },
  { value: '512100', label: '512100 南方中证1000ETF' },
  { value: '588000', label: '588000 华夏科创50ETF' },
  { value: '588080', label: '588080 易方达科创50ETF' },
];

export const EtfFlowPanel: React.FC = () => {
  const [windowKey, setWindowKey] = useState<'3m' | '6m' | '1y' | 'all'>('1y');
  const [navCode, setNavCode] = useState<string>('510300');
  const [loading, setLoading] = useState<boolean>(true);
  const [data, setData] = useState<any>(null);

  const loadEtfFlow = async (win = windowKey, nav = navCode, force = false) => {
    setLoading(true);
    try {
      const res = await apiFetch(
        `/api/macro/etf-flow?window=${win}&nav_code=${encodeURIComponent(nav)}&force=${force ? 'true' : 'false'}`
      );
      setData(res);
    } catch (e: any) {
      message.warning(e.message || '加载宽基 ETF 份额资金观察失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadEtfFlow(windowKey, navCode, false);
  }, [windowKey, navCode]);

  if (loading && !data) {
    return (
      <div style={{ textAlign: 'center', padding: '50px 0' }}>
        <Spin size="large" tip="正在同步上交所 8 只核心宽基 ETF 每日份额与单位净值..." />
      </div>
    );
  }

  if (!data?.available) {
    return (
      <Card>
        <Empty description={data?.message || '暂无宽基 ETF 份额数据'} />
        <div style={{ textAlign: 'center', marginTop: 12 }}>
          <Button icon={<ReloadOutlined />} onClick={() => loadEtfFlow(windowKey, navCode, true)}>
            重试同步
          </Button>
        </div>
      </Card>
    );
  }

  const series: any[] = data?.series || [];
  const stats = data?.stats || {};
  const activeNavCode = data?.nav_code || navCode;
  const activeNavName = data?.nav_name || '';
  const navSeriesLabel = `${activeNavCode} ${activeNavName ? activeNavName.replace(/ETF$/, '') : ''}单位净值(右轴)`;
  const etfOptions =
    (data?.etf_list || []).length > 0
      ? data.etf_list.map((it: any) => ({ value: it.code, label: `${it.code} ${it.name}` }))
      : DEFAULT_ETF_OPTIONS;

  const option = {
    tooltip: { trigger: 'axis' },
    legend: { top: 0, data: ['8只宽基ETF合计份额(亿份)', navSeriesLabel] },
    grid: { left: 16, right: 16, top: 38, bottom: 28, containLabel: true },
    xAxis: { type: 'category', boundaryGap: false, data: series.map((x) => x.date) },
    yAxis: [
      { type: 'value', name: '亿份', scale: true },
      { type: 'value', name: '净值', scale: true, splitLine: { show: false } },
    ],
    series: [
      {
        name: '8只宽基ETF合计份额(亿份)',
        type: 'line',
        showSymbol: false,
        data: series.map((x) => x.shares_yi),
        lineStyle: { width: 2.5, color: A_UP_COLOR },
        itemStyle: { color: A_UP_COLOR },
        areaStyle: { color: 'rgba(201, 42, 42, 0.08)' },
        markPoint: {
          symbolSize: 36,
          data: [
            { type: 'max', name: '峰值', label: { formatter: '峰 {c}' } },
            { type: 'min', name: '谷底', label: { formatter: '谷 {c}' }, itemStyle: { color: A_DOWN_COLOR } },
          ],
        },
      },
      {
        name: navSeriesLabel,
        type: 'line',
        yAxisIndex: 1,
        showSymbol: false,
        data: series.map((x) => x.nav ?? x.nav_510300),
        lineStyle: { width: 1.8, type: 'dashed', color: '#2563eb' },
        itemStyle: { color: '#2563eb' },
      },
    ],
  };

  return (
    <Card
      size="small"
      title={
        <Space wrap>
          <b>📊 沪市 8 只核心宽基 ETF 份额资金观察（盘后日频申赎）</b>
          <Tag color="blue">{data.start_date} ~ {data.end_date}</Tag>
          <Tag color="geekblue">{data.phase_label}</Tag>
        </Space>
      }
      extra={
        <Space wrap>
          <Select
            size="small"
            value={navCode}
            onChange={setNavCode}
            style={{ width: 210 }}
            options={etfOptions}
          />
          <Radio.Group
            size="small"
            value={windowKey}
            onChange={(e) => setWindowKey(e.target.value)}
            buttonStyle="solid"
          >
            <Radio.Button value="3m">近3月</Radio.Button>
            <Radio.Button value="6m">近6月</Radio.Button>
            <Radio.Button value="1y">近1年</Radio.Button>
            <Radio.Button value="all">完整区间</Radio.Button>
          </Radio.Group>
          <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => loadEtfFlow(windowKey, navCode, true)}>
            刷新份额
          </Button>
        </Space>
      }
    >
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={15}>
          <ReactEChart option={option} notMerge={true} style={{ height: 340 }} />
          <div style={{ marginTop: 8, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {(data.etf_list || []).map((it: any) => (
              <Tag
                key={it.code}
                color={it.code === activeNavCode ? 'volcano' : 'blue'}
                style={{ fontSize: 11.5, cursor: 'pointer' }}
                onClick={() => setNavCode(it.code)}
              >
                {it.name} ({it.code})
              </Tag>
            ))}
          </div>
        </Col>
        <Col xs={24} lg={9}>
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Card size="small" type="inner" title="区间观察（资金申赎节奏）" extra={<Tag color="processing">{data.phase_label}</Tag>}>
              <div style={{ fontSize: 12.5, color: '#0f172a', marginBottom: 10, lineHeight: 1.6 }}>
                {data.summary_text}
              </div>
              <Row gutter={[10, 10]}>
                <Col span={12}>
                  <Statistic title={`份额峰值 (${stats.peak_date})`} value={stats.peak_shares_yi} suffix="亿份" valueStyle={{ fontSize: 18, color: A_UP_COLOR }} />
                </Col>
                <Col span={12}>
                  <Statistic title={`峰后谷底 (${stats.trough_date})`} value={stats.trough_shares_yi} suffix="亿份" valueStyle={{ fontSize: 18, color: A_DOWN_COLOR }} />
                </Col>
                <Col span={12}>
                  <Statistic title={`最新份额 (${stats.latest_date})`} value={stats.latest_shares_yi} suffix="亿份" valueStyle={{ fontSize: 18, color: '#0f172a' }} />
                </Col>
                <Col span={12}>
                  <Statistic title="份额回补率" value={stats.recovery_ratio_pct} suffix="%" valueStyle={{ fontSize: 18, color: '#1677ff' }} />
                </Col>
              </Row>
              <div style={{ marginTop: 10, fontSize: 12, color: '#475569' }}>
                峰后回落：<b>{stats.drop_from_peak_pct}%</b> ｜ 谷底回升：<b style={{ color: A_UP_COLOR }}>+{stats.rebound_from_trough_pct}%</b>
              </div>
            </Card>

            <Alert
              type="info"
              showIcon
              message={<b>数据边界声明</b>}
              description={
                <div style={{ fontSize: 12, lineHeight: 1.6 }}>
                  {(data.boundaries || []).map((b: string, i: number) => (
                    <div key={i}>• {b}</div>
                  ))}
                </div>
              }
            />
          </Space>
        </Col>
      </Row>

      {Array.isArray(data.cross_market_spot) && data.cross_market_spot.length > 0 && (
        <Card
          size="small"
          type="inner"
          style={{ marginTop: 14 }}
          title="⚡ 沪深全市场代表性宽基 ETF 实时量价与活跃度对照（补充深市创业板 / 沪深300 / 中证1000）"
        >
          <Row gutter={[10, 10]}>
            {data.cross_market_spot.map((etf: any) => (
              <Col xs={12} sm={8} md={6} lg={4} key={etf.code}>
                <div
                  style={{
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                    borderRadius: 8,
                    padding: '8px 10px',
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <Tag color={etf.market === '深市' ? 'purple' : 'blue'} style={{ fontSize: 10.5, margin: 0, padding: '0 4px' }}>
                      {etf.market}
                    </Tag>
                    <span style={{ color: '#64748b', fontSize: 11 }}>{etf.code}</span>
                  </div>
                  <div style={{ marginTop: 4, fontWeight: 700, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    <StockHoverMiniChart code={etf.code} name={etf.name}>
                      <span style={{ cursor: 'pointer', color: '#0f172a' }}>{etf.name}</span>
                    </StockHoverMiniChart>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4 }}>
                    <b style={{ color: pctColor(etf.pct) }}>{fmtPct(etf.pct)}</b>
                    <span style={{ color: '#475569', fontSize: 11.5 }}>{etf.amount_yi ? `${etf.amount_yi}亿` : '--'}</span>
                  </div>
                  {etf.vol_ratio !== null && etf.vol_ratio !== undefined && (
                    <div style={{ fontSize: 11, color: etf.vol_ratio >= 1.8 ? '#cf1322' : '#64748b', marginTop: 2 }}>
                      量比：{etf.vol_ratio}x
                    </div>
                  )}
                </div>
              </Col>
            ))}
          </Row>
        </Card>
      )}
    </Card>
  );
};
