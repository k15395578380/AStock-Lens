import React from 'react';
import { Card, Col, Row, Tag, Tooltip, Typography } from 'antd';
import { fmtPct, pctColor } from '../../api';
import { StockHoverMiniChart } from '../../components/StockHoverMiniChart';

const { Text } = Typography;

interface IntradayHotAndQuadrantsProps {
  hotAggregation: any;
  quadrants: any[];
}

const FRESHNESS_COLOR: Record<string, string> = {
  实时: 'green',
  '缓存(10m)': 'blue',
  最近快照: 'orange',
  需Cookie: 'red',
  限流冷却: 'volcano',
  接口异常: 'red',
  暂不可用: 'default',
};

export const IntradayHotAndQuadrants: React.FC<IntradayHotAndQuadrantsProps> = ({
  hotAggregation,
  quadrants,
}) => {
  const hotPlatforms: any[] = hotAggregation?.platforms || [];

  return (
    <>
      {hotPlatforms.length > 0 && (
        <Card
          size="small"
          title="🔥 多平台实时热股榜（东财长缓存防限流 · 状态透明 · 悬停看分时）"
          extra={
            <Text type="secondary" style={{ fontSize: 11.5 }}>
              可用平台 {hotAggregation?.live_platforms ?? 0}/{hotAggregation?.total_platforms ?? hotPlatforms.length}
            </Text>
          }
        >
          <Row gutter={[12, 12]}>
            {hotPlatforms.map((pl: any) => (
              <Col xs={24} sm={12} lg={6} key={pl.key}>
                <Card
                  size="small"
                  type="inner"
                  title={
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: 13 }}>{pl.label}</span>
                      <Tooltip title={pl.status_reason || `采集于 ${pl.captured_at || '--'}`}>
                        <Tag
                          color={FRESHNESS_COLOR[pl.freshness] || 'default'}
                          style={{ margin: 0, fontSize: 11 }}
                        >
                          {pl.freshness}
                        </Tag>
                      </Tooltip>
                    </div>
                  }
                  bodyStyle={{ padding: '8px 10px' }}
                >
                  {pl.status_reason && (
                    <div style={{ fontSize: 11, color: '#64748b', marginBottom: 6, lineHeight: 1.4 }}>
                      {pl.status_reason}
                    </div>
                  )}
                  <div style={{ maxHeight: 220, overflowY: 'auto', paddingRight: 4 }}>
                    {(pl.items || []).slice(0, 10).length === 0 ? (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {pl.status_reason || '暂无数据'}
                      </Text>
                    ) : (
                      (pl.items || []).slice(0, 10).map((it: any) => (
                        <div
                          key={`${pl.key}-${it.code}`}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            padding: '4px 0',
                            borderBottom: '1px dashed #f1f5f9',
                            fontSize: 12.5,
                          }}
                        >
                          <StockHoverMiniChart code={it.code} name={it.name}>
                            <span>
                              <Tag color={it.rank <= 3 ? 'red' : 'default'} style={{ marginRight: 5, padding: '0 4px', fontSize: 11 }}>
                                {it.rank}
                              </Tag>
                              <b>{it.name}</b> <Text type="secondary" style={{ fontSize: 11 }}>{it.code}</Text>
                            </span>
                          </StockHoverMiniChart>
                          <span style={{ color: pctColor(it.pct), fontWeight: 700 }}>
                            {it.pct !== null && it.pct !== undefined ? fmtPct(it.pct) : (it.price ?? '--')}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </Card>
              </Col>
            ))}
          </Row>
        </Card>
      )}

      <Card
        size="small"
        title="🎯 重点关注三大板块（高息红利 · 成长科技 · 短线题材 · 悬停看分时）"
      >
        <Row gutter={[12, 12]}>
          {(quadrants || []).slice(0, 3).map((q: any) => (
            <Col xs={24} md={8} key={q.title}>
              <Card
                size="small"
                type="inner"
                title={
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontSize: 13.5 }}>{q.title}</span>
                    <Tag color={(q.avg_pct ?? 0) >= 0 ? 'red' : 'green'} style={{ margin: 0 }}>
                      均值 {fmtPct(q.avg_pct)}
                    </Tag>
                  </div>
                }
                bodyStyle={{ padding: '8px 12px' }}
              >
                <div style={{ fontSize: 11.5, color: '#64748b', marginBottom: 6 }}>{q.subtitle}</div>
                <div style={{ maxHeight: 220, overflowY: 'auto', paddingRight: 4 }}>
                  {(q.stocks || []).map((st: any) => (
                    <div
                      key={st.code}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        fontSize: 12.5,
                        padding: '4px 0',
                        borderBottom: '1px dashed #f1f5f9',
                      }}
                    >
                      <StockHoverMiniChart code={st.code} name={st.name}>
                        <span>
                          <b>{st.name}</b> <Text type="secondary" style={{ fontSize: 11 }}>{st.code}</Text>
                        </span>
                      </StockHoverMiniChart>
                      <span style={{ color: pctColor(st.pct), fontWeight: 700 }}>{fmtPct(st.pct)}</span>
                    </div>
                  ))}
                </div>
              </Card>
            </Col>
          ))}
        </Row>
      </Card>
    </>
  );
};
