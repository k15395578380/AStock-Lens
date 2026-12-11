import React, { useState } from 'react';
import { Button, Card, Col, Empty, Row, Space, Spin, Tag, Typography } from 'antd';
import ReactEChart from '../../components/ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, apiFetch, fmtNum, fmtPct, pctColor } from '../../api';

const { Text } = Typography;

interface ReviewIndexPanelProps {
  indices: any[];
  totalTurnoverYi?: number | null;
  prevTurnoverYi?: number | null;
  diffYi?: number | null;
  diffPct?: number | null;
}

export const ReviewIndexPanel: React.FC<ReviewIndexPanelProps> = ({
  indices,
  totalTurnoverYi,
  prevTurnoverYi,
  diffYi,
  diffPct,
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

  return (
    <Card
      size="small"
      title="① 六大核心指数与量能对比"
      extra={<Text type="secondary" style={{ fontSize: 11.5 }}>点击指数卡片看分时</Text>}
    >
      <Row gutter={[8, 8]}>
        {(indices || []).slice(0, 6).map((idx: any) => {
          const sym = idx.symbol || idx.code || idx.name;
          const isSelected = activeIdx && (activeIdx.symbol || activeIdx.code || activeIdx.name) === sym;
          const isUp = (idx.pct ?? 0) >= 0;
          return (
            <Col xs={12} sm={8} key={sym}>
              <div
                onClick={() => handleSelectIndex(idx)}
                style={{
                  padding: '7px 9px',
                  borderRadius: 8,
                  cursor: 'pointer',
                  background: isUp ? '#fff1f2' : '#f0fdf4',
                  border: isSelected ? '2px solid #1d4ed8' : `1px solid ${isUp ? '#fecdd3' : '#bbf7d0'}`,
                  transition: 'all 0.15s ease',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, gap: 4 }}>
                  <Text strong ellipsis>{idx.name}</Text>
                  <span style={{ color: pctColor(idx.pct), fontWeight: 700, flexShrink: 0 }}>{fmtPct(idx.pct)}</span>
                </div>
                <div style={{ fontSize: 16, fontWeight: 800, color: pctColor(idx.pct), marginTop: 2 }}>
                  {fmtNum(idx.price, 2)}
                </div>
              </div>
            </Col>
          );
        })}
      </Row>

      {activeIdx && (
        <div
          style={{
            marginTop: 10,
            padding: '8px 10px',
            borderRadius: 8,
            background: '#f8fafc',
            border: '1px solid #cbd5e1',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
            <Space size={6}>
              <Text strong style={{ fontSize: 12.5 }}>{activeIdx.name} 分时走势</Text>
              <Tag color={(activeIdx.pct ?? 0) >= 0 ? 'red' : 'green'} style={{ margin: 0 }}>
                {fmtNum(activeIdx.price, 2)} ({fmtPct(activeIdx.pct)})
              </Tag>
            </Space>
            <Button size="small" type="link" style={{ padding: 0 }} onClick={() => { setActiveIdx(null); setIdxCurve(null); }}>
              收起
            </Button>
          </div>
          {idxCurveLoading ? (
            <div style={{ height: 150, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Spin size="small" tip="加载分时走势..." />
            </div>
          ) : idxCurve?.points?.length > 1 ? (
            <ReactEChart
              style={{ height: 155 }}
              option={{
                grid: { left: 46, right: 14, top: 12, bottom: 22 },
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

      <div
        style={{
          marginTop: 10,
          padding: '10px 12px',
          borderRadius: 8,
          background: '#0f172a',
          color: '#fff',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
        }}
      >
        <div>
          <div style={{ fontSize: 12, color: '#94a3b8' }}>沪深两市全天成交额</div>
          <div style={{ fontSize: 20, fontWeight: 800 }}>
            {totalTurnoverYi ? `${totalTurnoverYi.toLocaleString()} 亿` : '--'}
          </div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontSize: 12, color: '#94a3b8' }}>
            较昨日（{prevTurnoverYi ? `${prevTurnoverYi.toLocaleString()}亿` : '--'}）
          </div>
          <div
            style={{
              fontSize: 15,
              fontWeight: 700,
              color: (diffYi ?? 0) >= 0 ? '#f87171' : '#4ade80',
            }}
          >
            {diffYi !== null && diffYi !== undefined
              ? `${diffYi >= 0 ? '放量 +' : '缩量 '}${diffYi} 亿 (${(diffPct ?? 0) >= 0 ? '+' : ''}${diffPct}%)`
              : '--'}
          </div>
        </div>
      </div>
    </Card>
  );
};
