import React, { useState } from 'react';
import { Alert, Button, Card, Col, Row, Space, Tag, Typography } from 'antd';
import { CopyOutlined, DownOutlined, RadarChartOutlined, SoundOutlined, UpOutlined } from '@ant-design/icons';
import { fmtPct, pctColor } from '../../api';
import { StockHoverMiniChart } from '../../components/StockHoverMiniChart';
import { copyTextWithComplianceCheck } from '../../utils/cardExport';

const { Text } = Typography;

interface IntradayAuctionAndEtfRadarProps {
  openingAuction?: any;
  etfPulseRadar?: any;
}

export const IntradayAuctionAndEtfRadar: React.FC<IntradayAuctionAndEtfRadarProps> = ({
  openingAuction,
  etfPulseRadar,
}) => {
  const defaultOpen = Boolean(openingAuction?.is_morning_window || etfPulseRadar?.has_pulse);
  const [expanded, setExpanded] = useState<boolean>(defaultOpen);

  const openIndices: any[] = openingAuction?.open_indices || [];
  const etfs: any[] = etfPulseRadar?.etfs || [];
  const pulses: any[] = etfPulseRadar?.pulses || [];

  if (!openIndices.length && !etfs.length) return null;

  return (
    <Card
      size="small"
      bodyStyle={{ padding: expanded ? '12px 16px' : '8px 16px' }}
      style={{ borderLeft: pulses.length > 0 ? '4px solid #cf1322' : '4px solid #1677ff' }}
    >
      <Row justify="space-between" align="middle" gutter={[8, 8]}>
        <Col>
          <Space wrap size={8}>
            <SoundOutlined style={{ color: '#1677ff' }} />
            <b>09:25 竞价定调</b>
            {openingAuction?.tone_tag && <Tag color={openingAuction.tone_color || 'default'}>{openingAuction.tone_tag}</Tag>}
            {openingAuction?.prev_zt_open_avg_pct !== null && openingAuction?.prev_zt_open_avg_pct !== undefined && (
              <span style={{ fontSize: 12.5, color: '#334155' }}>
                昨涨停今开溢价：<b style={{ color: pctColor(openingAuction.prev_zt_open_avg_pct) }}>{fmtPct(openingAuction.prev_zt_open_avg_pct)}</b>
                <Text type="secondary" style={{ fontSize: 11.5, marginLeft: 4 }}>
                  (红开 {openingAuction.prev_zt_high_open_ratio})
                </Text>
              </span>
            )}
            <span style={{ color: '#cbd5e1' }}>｜</span>
            <RadarChartOutlined style={{ color: pulses.length > 0 ? '#cf1322' : '#64748b' }} />
            <b>宽基 ETF 分时脉冲雷达</b>
            {pulses.length > 0 ? (
              <Tag color="volcano">⚡ 捕获 {pulses.length} 次突发巨量脉冲</Tag>
            ) : (
              <Tag color="default">成交平稳（无 ≥4.2x 均量异常脉冲）</Tag>
            )}
          </Space>
        </Col>
        <Col>
          <Space size={6}>
            {openingAuction?.wechat_brief && (
              <Button
                size="small"
                icon={<CopyOutlined />}
                onClick={() => copyTextWithComplianceCheck(openingAuction.wechat_brief, '09:25 开盘竞价速评', openingAuction)}
              >
                复制竞价速评
              </Button>
            )}
            <Button
              size="small"
              type="link"
              style={{ padding: 0 }}
              icon={expanded ? <UpOutlined /> : <DownOutlined />}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? '收起详情' : '展开详情'}
            </Button>
          </Space>
        </Col>
      </Row>

      {expanded && (
        <Row gutter={[14, 12]} style={{ marginTop: 12 }}>
          <Col xs={24} lg={11}>
            <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '10px 12px', height: '100%' }}>
              <div style={{ fontSize: 12.5, fontWeight: 700, color: '#0f172a', marginBottom: 8 }}>
                🌅 09:25 四大宽基开盘高低开 vs 当前现价
              </div>
              <Row gutter={[8, 8]}>
                {openIndices.map((it: any) => (
                  <Col span={6} key={it.symbol}>
                    <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 6, padding: '6px 8px', textAlign: 'center' }}>
                      <div style={{ fontSize: 11.5, color: '#475569' }}>{it.name}</div>
                      <div style={{ fontSize: 12.5, fontWeight: 800, color: pctColor(it.open_pct), marginTop: 2 }}>
                        开 {fmtPct(it.open_pct)}
                      </div>
                      <div style={{ fontSize: 11, color: '#64748b' }}>现 {fmtPct(it.current_pct)}</div>
                    </div>
                  </Col>
                ))}
              </Row>
              {(openingAuction?.top_auction_leaders || []).length > 0 && (
                <div style={{ fontSize: 12, color: '#334155', marginTop: 8 }}>
                  🔥 昨涨停竞价前排：<b>{openingAuction.top_auction_leaders.join('、')}</b>
                </div>
              )}
            </div>
          </Col>

          <Col xs={24} lg={13}>
            <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8, padding: '10px 12px', height: '100%' }}>
              <div style={{ fontSize: 12.5, fontWeight: 700, color: '#0f172a', marginBottom: 8 }}>
                🛡️ 沪深四大护盘/风向宽基 ETF 分时量能监控（悬停看真实分时）
              </div>
              <Row gutter={[8, 8]} style={{ marginBottom: pulses.length > 0 ? 8 : 0 }}>
                {etfs.map((e: any) => (
                  <Col span={6} key={e.code}>
                    <div style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 6, padding: '6px 8px' }}>
                      <div style={{ fontSize: 12, fontWeight: 700 }}>
                        <StockHoverMiniChart code={e.code} name={e.name}>
                          <span style={{ cursor: 'pointer', color: '#1d4ed8' }}>{e.name}</span>
                        </StockHoverMiniChart>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginTop: 2 }}>
                        <b style={{ color: pctColor(e.latest_pct) }}>{fmtPct(e.latest_pct)}</b>
                        <span style={{ color: '#64748b' }}>{e.day_amount_yi ? `${e.day_amount_yi}亿` : '--'}</span>
                      </div>
                    </div>
                  </Col>
                ))}
              </Row>
              {pulses.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  style={{ padding: '6px 10px' }}
                  message={
                    <div style={{ fontSize: 12 }}>
                      {pulses.slice(0, 3).map((p: any, i: number) => (
                        <div key={i}>
                          • <b>{p.time} {p.name}({p.code})</b>：单分钟成交 <b>{p.minute_amt_yi} 亿</b>（日内均量的 <b style={{ color: '#cf1322' }}>{p.multiple} 倍</b> · {p.action}）
                        </div>
                      ))}
                    </div>
                  }
                />
              )}
            </div>
          </Col>
        </Row>
      )}
    </Card>
  );
};
