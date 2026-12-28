import React, { useState } from 'react';
import { Card, Col, Row, Space, Typography } from 'antd';
import { GlobalOutlined } from '@ant-design/icons';
import ReactEChart from '../../components/ReactEChart';
import { A_DOWN_COLOR, A_UP_COLOR, fmtPct, pctColor } from '../../api';
import { MiniIntradaySvg } from './MorningShared';

const { Text } = Typography;

interface MorningOverseasPanelProps {
  intradayList: any[];
  rateAnchors: any[];
  fallbackAnchors?: any[];
}

export const MorningOverseasPanel: React.FC<MorningOverseasPanelProps> = ({
  intradayList,
  rateAnchors,
  fallbackAnchors = [],
}) => {
  const [activeIntraIdx, setActiveIntraIdx] = useState<number>(0);

  const activeIntra = intradayList[activeIntraIdx] || intradayList[0];
  const activePts = activeIntra?.points || [];
  const isActUp = (activeIntra?.pct ?? 0) >= 0;

  const intraDetailOption = activeIntra
    ? {
        tooltip: {
          trigger: 'axis',
          formatter: (params: any) => {
            const p = params?.[0];
            if (!p) return '';
            const raw = activePts[p.dataIndex] || {};
            return `<b>${activeIntra.name}</b> (${raw.t})<br/>指数点位：<b>${raw.v}</b><br/>较昨收涨跌：<b>${raw.pct > 0 ? '+' : ''}${raw.pct}%</b>`;
          },
        },
        grid: { left: 54, right: 18, top: 24, bottom: 24 },
        xAxis: { type: 'category', boundaryGap: false, data: activePts.map((x: any) => x.t) },
        yAxis: { type: 'value', scale: true },
        series: [
          {
            name: activeIntra.name,
            type: 'line',
            showSymbol: false,
            data: activePts.map((x: any) => x.v),
            lineStyle: { width: 2, color: isActUp ? A_UP_COLOR : A_DOWN_COLOR },
            areaStyle: { color: isActUp ? 'rgba(207,19,34,0.09)' : 'rgba(22,163,74,0.09)' },
            markLine: activeIntra.prev_close
              ? {
                  silent: true,
                  symbol: 'none',
                  lineStyle: { type: 'dashed', color: '#64748b' },
                  data: [{ yAxis: activeIntra.prev_close, label: { formatter: `昨收 ${activeIntra.prev_close}` } }],
                }
              : undefined,
          },
        ],
      }
    : null;

  return (
    <Card
      size="small"
      title={
        <Space>
          <GlobalOutlined style={{ color: '#1677ff' }} />
          <span>① 隔夜全球核心指数分时走势图（点击任意卡片放大查看细节）</span>
        </Space>
      }
    >
      {intradayList.length > 0 ? (
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Row gutter={[8, 8]}>
            {intradayList.map((it: any, idx: number) => {
              const selected = idx === activeIntraIdx;
              return (
                <Col xs={12} sm={8} key={it.code}>
                  <div
                    onClick={() => setActiveIntraIdx(idx)}
                    style={{
                      cursor: 'pointer',
                      padding: '6px 8px',
                      borderRadius: 8,
                      border: `1.5px solid ${selected ? '#1677ff' : '#e2e8f0'}`,
                      background: selected ? '#f0f7ff' : '#fff',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                      <b>{it.name}</b>
                      <span style={{ color: pctColor(it.pct), fontWeight: 700 }}>{fmtPct(it.pct)}</span>
                    </div>
                    <div style={{ fontSize: 12.5, fontWeight: 700, color: '#334155', marginBottom: 2 }}>{it.last}</div>
                    <MiniIntradaySvg points={it.points} prevClose={it.prev_close} pct={it.pct} height={36} />
                  </div>
                </Col>
              );
            })}
            {rateAnchors.map((ra: any, idx: number) => (
              <Col xs={12} sm={8} key={`rate-${idx}`}>
                <div style={{ padding: '8px 10px', borderRadius: 8, border: '1px solid #f1f5f9', background: '#f8fafc', height: '100%' }}>
                  <div style={{ fontSize: 12, color: '#64748b' }}>{ra.name}</div>
                  <div style={{ fontSize: 15, fontWeight: 800, color: '#0f172a', marginTop: 6 }}>{ra.value}</div>
                  <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 4 }}>跨市场定价锚</div>
                </div>
              </Col>
            ))}
          </Row>

          {intraDetailOption && (
            <div style={{ background: '#fafafa', borderRadius: 8, padding: '6px 8px', border: '1px solid #f0f0f0' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '0 6px' }}>
                <span>
                  <b>{activeIntra.name}</b> 最新交易日 1 分钟级分时走势（{activeIntra.session_date}）
                </span>
                <span style={{ color: pctColor(activeIntra.pct), fontWeight: 700 }}>
                  收 {activeIntra.last} ({fmtPct(activeIntra.pct)})
                </span>
              </div>
              <ReactEChart option={intraDetailOption} notMerge={true} style={{ height: 185 }} />
            </div>
          )}
        </Space>
      ) : fallbackAnchors.length > 0 || rateAnchors.length > 0 ? (
        <Row gutter={[8, 8]}>
          {fallbackAnchors.map((a: any, idx: number) => (
            <Col xs={12} sm={8} key={`fb-${idx}`}>
              <div style={{ padding: '8px 10px', borderRadius: 8, border: '1px solid #e2e8f0', background: '#fff' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                  <b>{a.name}</b>
                  {a.pct !== null && a.pct !== undefined && (
                    <span style={{ color: pctColor(a.pct), fontWeight: 700 }}>{fmtPct(a.pct)}</span>
                  )}
                </div>
                <div style={{ fontSize: 14, fontWeight: 700, color: '#0f172a', marginTop: 4 }}>{a.value ?? '--'}</div>
              </div>
            </Col>
          ))}
          {rateAnchors.map((ra: any, idx: number) => (
            <Col xs={12} sm={8} key={`rate-fb-${idx}`}>
              <div style={{ padding: '8px 10px', borderRadius: 8, border: '1px solid #f1f5f9', background: '#f8fafc' }}>
                <div style={{ fontSize: 12, color: '#64748b' }}>{ra.name}</div>
                <div style={{ fontSize: 15, fontWeight: 800, color: '#0f172a', marginTop: 6 }}>{ra.value}</div>
              </div>
            </Col>
          ))}
        </Row>
      ) : (
        <Text type="secondary">外盘分时通道暂未返回，请点击右上角「刷新外盘与要闻」重试</Text>
      )}
    </Card>
  );
};
