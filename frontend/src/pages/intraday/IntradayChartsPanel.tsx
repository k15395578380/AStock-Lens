import React from 'react';
import { Card, Col, Row, Tag, Typography } from 'antd';
import ReactEChart from '../../components/ReactEChart';
import { A_DOWN_BAR, A_DOWN_COLOR, A_FLAT_COLOR, A_UP_BAR, A_UP_COLOR } from '../../api';

const { Text } = Typography;

interface IntradayChartsPanelProps {
  intradayChart: any;
  breadth: any;
}

const SERIES_COLORS: Record<string, string> = {
  sh000001: '#0f172a',
  sz399001: '#7c3aed',
  sz399006: A_UP_COLOR,
  sh000300: '#2563eb',
  sh000688: '#d97706',
};

export const IntradayChartsPanel: React.FC<IntradayChartsPanelProps> = ({
  intradayChart,
  breadth,
}) => {
  const chartTimes: string[] = intradayChart?.times || [];
  const chartSeries: any[] = intradayChart?.series || [];
  const chartMarkers: any[] = intradayChart?.markers || [];
  const chartTimeline: any[] = intradayChart?.timeline || [];

  const overlayOption = {
    tooltip: {
      trigger: 'axis',
      formatter: (params: any) => {
        if (!Array.isArray(params)) {
          if (params?.componentType === 'markPoint' && params?.data?.markerMeta) {
            const mk = params.data.markerMeta;
            const color = mk.direction === 'up' ? A_UP_COLOR : A_DOWN_COLOR;
            return `<div style="max-width:300px;white-space:normal;line-height:1.5;">
              <div style="font-weight:700;color:${color};">${mk.time} · ${mk.tag} (${mk.value_text})</div>
              <div style="font-size:12px;color:#334155;margin-top:3px;">${mk.detail}</div>
            </div>`;
          }
          return '';
        }
        const first = params[0];
        const t = first?.axisValue || '';
        const lines = params.map((p: any) => {
          const val = p.value !== null && p.value !== undefined ? `${p.value >= 0 ? '+' : ''}${p.value}%` : '--';
          return `${p.marker} ${p.seriesName}: <b>${val}</b>`;
        });
        const hitMk = chartMarkers.find((m) => m.time === t);
        if (hitMk) {
          const color = hitMk.direction === 'up' ? A_UP_COLOR : A_DOWN_COLOR;
          lines.push(
            `<div style="margin-top:5px;padding-top:5px;border-top:1px dashed #cbd5e1;max-width:280px;white-space:normal;font-size:11.5px;">
              <b style="color:${color};">${hitMk.tag}：</b>${hitMk.detail}
            </div>`
          );
        }
        return `<div style="font-size:12px;"><b>${t}</b><br/>${lines.join('<br/>')}</div>`;
      },
    },
    legend: { top: 0, data: chartSeries.map((s) => s.name) },
    grid: { left: 48, right: 24, top: 48, bottom: 36 },
    xAxis: { type: 'category', boundaryGap: false, data: chartTimes },
    yAxis: { type: 'value', axisLabel: { formatter: '{value}%' }, scale: true },
    series: chartSeries.map((s) => ({
      name: s.name,
      type: 'line',
      showSymbol: false,
      data: s.data,
      lineStyle: { width: 2, color: SERIES_COLORS[s.symbol] || '#64748b' },
      itemStyle: { color: SERIES_COLORS[s.symbol] || '#64748b' },
      ...(s.symbol === 'sh000001' && chartMarkers.length > 0
        ? {
            markPoint: {
              symbol: 'circle',
              symbolSize: 7,
              tooltip: { trigger: 'item' },
              data: chartMarkers.map((mk) => {
                const isUp = mk.direction === 'up';
                const color = isUp ? A_UP_COLOR : A_DOWN_COLOR;
                const borderColor = isUp ? '#fca5a5' : '#86efac';
                // 波峰/下跌置曲线上方，波谷/急拉置曲线下方，避免遮挡走势
                const isTop = !isUp;
                let pos: string = isTop ? 'top' : 'bottom';
                if (mk.align_edge === 'right') {
                  pos = isTop ? 'topLeft' : 'bottomLeft';
                } else if (mk.align_edge === 'left') {
                  pos = isTop ? 'topRight' : 'bottomRight';
                }
                return {
                  name: mk.tag,
                  coord: [mk.time, mk.y_pct],
                  value: mk.short_label || mk.tag,
                  markerMeta: mk,
                  itemStyle: {
                    color,
                    borderColor: '#ffffff',
                    borderWidth: 1.5,
                  },
                  label: {
                    show: true,
                    position: pos,
                    distance: 8,
                    formatter: () => mk.short_label || mk.tag,
                    backgroundColor: 'rgba(255, 255, 255, 0.92)',
                    borderColor,
                    borderWidth: 1,
                    borderRadius: 4,
                    padding: [2, 5],
                    color,
                    fontSize: 10,
                    fontWeight: 600,
                  },
                };
              }),
            },
          }
        : {}),
    })),
  };

  const breadthBuckets: any[] = breadth?.buckets || [];
  const breadthOption = {
    tooltip: { trigger: 'axis' },
    grid: { left: 42, right: 12, top: 20, bottom: 42 },
    xAxis: {
      type: 'category',
      data: breadthBuckets.map((b) => b.label),
      axisLabel: { fontSize: 10, interval: 0, rotate: 25 },
    },
    yAxis: { type: 'value', splitLine: { lineStyle: { type: 'dashed' } } },
    series: [
      {
        type: 'bar',
        data: breadthBuckets.map((b) => ({
          value: b.count,
          itemStyle: {
            color:
              b.label.includes('跌') || b.label.includes('-')
                ? A_DOWN_BAR
                : b.label === '平盘'
                  ? A_FLAT_COLOR
                  : A_UP_BAR,
            borderRadius: [4, 4, 0, 0],
          },
        })),
        label: { show: true, position: 'top', fontSize: 10.5 },
      },
    ],
  };

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={13}>
        <Card
          size="small"
          title="📈 大盘指数分时走势（同步拉升 · 快速杀跌 · 同花顺行业联动）"
          extra={<Text type="secondary" style={{ fontSize: 11.5 }}>红=同步拉升 · 绿=同步杀跌</Text>}
        >
          <ReactEChart option={overlayOption} notMerge={true} style={{ height: 320 }} />
          {chartTimeline.length > 0 && (
            <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px dashed #e2e8f0' }}>
              <div style={{ fontSize: 12, fontWeight: 700, color: '#334155', marginBottom: 4 }}>
                📍 盘中同步拉升 / 杀跌与同花顺行业跟动
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 115, overflowY: 'auto' }}>
                {chartTimeline.slice(0, 8).map((ev: any, idx: number) => (
                  <div key={idx} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
                    <Text type="secondary" style={{ fontSize: 11.5, minWidth: 38 }}>{ev.time}</Text>
                    <Tag color={ev.direction === 'up' ? 'red' : 'green'} style={{ margin: 0, fontSize: 11 }}>
                      {ev.tag}
                    </Tag>
                    <span style={{ color: '#0f172a' }}>{ev.detail}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      </Col>
      <Col xs={24} lg={11}>
        <Card size="small" title="🌡️ 全市场涨跌分布直方图（含创业板/科创板 20cm 分档）">
          {breadthBuckets.length > 0 ? (
            <ReactEChart option={breadthOption} notMerge={true} style={{ height: 320 }} />
          ) : (
            <div style={{ height: 320, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#94a3b8' }}>
              暂无全市场分布快照（可能受数据源限流影响）
            </div>
          )}
        </Card>
      </Col>
    </Row>
  );
};
