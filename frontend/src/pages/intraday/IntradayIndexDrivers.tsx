import React, { useState } from 'react';
import { Alert, Button, Card, Col, Empty, Row, Space, Spin, Table, Tag, Typography } from 'antd';
import ReactEChart from '../../components/ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, fmtNum, fmtPct, pctColor } from '../../api';
import { StockHoverMiniChart } from '../../components/StockHoverMiniChart';

const { Text } = Typography;

interface IntradayIndexDriversProps {
  indicesBar: any[];
  indexDrivers: any;
}

export const IntradayIndexDrivers: React.FC<IntradayIndexDriversProps> = ({
  indicesBar,
  indexDrivers,
}) => {
  const [activeIdx, setActiveIdx] = useState<any>(null);
  const [idxCurveLoading, setIdxCurveLoading] = useState(false);
  const [idxCurve, setIdxCurve] = useState<any>(null);

  const handleSelectIndex = async (idx: any) => {
    const sym = idx.symbol || idx.code;
    if (!sym) return;
    if (activeIdx && (activeIdx.symbol || activeIdx.code) === sym) {
      setActiveIdx(null);
      setIdxCurve(null);
      return;
    }
    setActiveIdx(idx);
    setIdxCurveLoading(true);
    try {
      const res = await apiFetch(`/api/intraday/mini-curve?symbol=${encodeURIComponent(sym)}&is_index=true`);
      setIdxCurve(res);
    } catch {
      setIdxCurve({ available: false, points: [] });
    } finally {
      setIdxCurveLoading(false);
    }
  };

  const drv = indexDrivers || {};
  const verdict = drv.structure_verdict || {};

  const heavyCols = [
    {
      title: '权重股',
      dataIndex: 'name',
      render: (t: string, r: any) => (
        <StockHoverMiniChart code={r.code} name={t}>
          <span style={{ borderBottom: '1px dashed #cbd5e1' }}>
            <b>{t}</b> <Text type="secondary" style={{ fontSize: 11 }}>{r.role_tag}</Text>
          </span>
        </StockHoverMiniChart>
      ),
    },
    {
      title: '涨跌幅',
      dataIndex: 'pct',
      align: 'right' as const,
      render: (v: number) => <span style={{ color: pctColor(v), fontWeight: 700 }}>{fmtPct(v)}</span>,
    },
    {
      title: '贡献点数',
      dataIndex: 'est_index_points',
      align: 'right' as const,
      render: (v: number) => <b style={{ color: pctColor(v) }}>{v > 0 ? `+${v}` : v}</b>,
    },
  ];

  return (
    <Card
      size="small"
      title="① 核心指数实时涨跌 & 权重股拉升/拖累拆解"
      extra={<Text type="secondary" style={{ fontSize: 11.5 }}>点击指数卡片看分时 · 悬停权重股看分时</Text>}
    >
      <Row gutter={[10, 10]} style={{ marginBottom: 12 }}>
        {(indicesBar || []).slice(0, 6).map((idx: any) => {
          const sym = idx.symbol || idx.code || idx.name;
          const isSelected = activeIdx && (activeIdx.symbol || activeIdx.code || activeIdx.name) === sym;
          const isUp = (idx.pct ?? 0) >= 0;
          return (
            <Col xs={12} sm={8} md={4} key={sym}>
              <div
                onClick={() => handleSelectIndex(idx)}
                style={{
                  padding: '8px 10px',
                  borderRadius: 8,
                  cursor: 'pointer',
                  background: isUp ? '#fff1f2' : '#f0fdf4',
                  border: isSelected ? '2px solid #1d4ed8' : `1px solid ${isUp ? '#fecdd3' : '#bbf7d0'}`,
                  transition: 'all 0.15s ease',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, gap: 4 }}>
                  <Text strong ellipsis>{idx.name}</Text>
                  <span style={{ color: pctColor(idx.pct), fontWeight: 700, flexShrink: 0 }}>{fmtPct(idx.pct)}</span>
                </div>
                <div style={{ fontSize: 18, fontWeight: 800, color: pctColor(idx.pct), marginTop: 2 }}>
                  {fmtNum(idx.price, 2)}
                </div>
                {idx.amount_yi ? (
                  <div style={{ fontSize: 11, color: '#64748b' }}>成交 {idx.amount_yi} 亿</div>
                ) : null}
              </div>
            </Col>
          );
        })}
      </Row>

      {activeIdx && (
        <div
          style={{
            marginBottom: 12,
            padding: '8px 12px',
            borderRadius: 8,
            background: '#f8fafc',
            border: '1px solid #cbd5e1',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
            <Space size={6}>
              <Text strong style={{ fontSize: 12.5 }}>{activeIdx.name} 实时分时走势</Text>
              <Tag color={(activeIdx.pct ?? 0) >= 0 ? 'red' : 'green'} style={{ margin: 0 }}>
                {fmtNum(activeIdx.price, 2)} ({fmtPct(activeIdx.pct)})
              </Tag>
            </Space>
            <Button size="small" type="link" style={{ padding: 0 }} onClick={() => { setActiveIdx(null); setIdxCurve(null); }}>
              收起
            </Button>
          </div>
          {idxCurveLoading ? (
            <div style={{ height: 155, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Spin size="small" tip="加载分时走势..." />
            </div>
          ) : idxCurve?.points?.length > 1 ? (
            <ReactEChart
              style={{ height: 160 }}
              option={{
                grid: { left: 48, right: 16, top: 12, bottom: 22 },
                tooltip: {
                  trigger: 'axis',
                  formatter: (params: any) => {
                    const p = Array.isArray(params) ? params[0] : params;
                    const pt = idxCurve.points[p.dataIndex];
                    if (!pt) return '';
                    return `${pt.time}<br/>点位：<b>${pt.price}</b> (${pt.pct >= 0 ? '+' : ''}${pt.pct}%)`;
                  },
                },
                xAxis: {
                  type: 'category',
                  data: idxCurve.points.map((p: any) => p.time),
                  axisLabel: { fontSize: 10, color: '#64748b' },
                },
                yAxis: {
                  type: 'value',
                  scale: true,
                  axisLabel: { fontSize: 10, color: '#64748b' },
                  splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
                },
                series: [
                  {
                    type: 'line',
                    showSymbol: false,
                    data: idxCurve.points.map((p: any) => p.price),
                    lineStyle: { width: 1.8, color: (activeIdx.pct ?? 0) >= 0 ? A_UP_COLOR : A_DOWN_COLOR },
                    areaStyle: {
                      color: (activeIdx.pct ?? 0) >= 0 ? 'rgba(207,19,34,0.10)' : 'rgba(22,163,74,0.10)',
                    },
                    markLine: idxCurve.pre_close
                      ? {
                          silent: true,
                          symbol: 'none',
                          lineStyle: { color: '#94a3b8', type: 'dashed' },
                          data: [{ yAxis: idxCurve.pre_close }],
                        }
                      : undefined,
                  },
                ],
              }}
            />
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无该指数分时数据" />
          )}
        </div>
      )}

      <Alert
        type={verdict.type || 'info'}
        showIcon
        message={verdict.title}
        description={verdict.detail}
        style={{ marginBottom: 10 }}
      />
      <Row gutter={[12, 12]}>
        <Col xs={24} md={12}>
          <div style={{ fontSize: 12, fontWeight: 700, color: '#cf1322', marginBottom: 4 }}>🔺 拉升指数权重股</div>
          <Table size="small" rowKey="code" pagination={false} dataSource={drv.top_lifters || []} columns={heavyCols} />
        </Col>
        <Col xs={24} md={12}>
          <div style={{ fontSize: 12, fontWeight: 700, color: '#15803d', marginBottom: 4 }}>🔻 拖累指数权重股</div>
          <Table size="small" rowKey="code" pagination={false} dataSource={drv.top_draggers || []} columns={heavyCols} />
        </Col>
      </Row>
    </Card>
  );
};
