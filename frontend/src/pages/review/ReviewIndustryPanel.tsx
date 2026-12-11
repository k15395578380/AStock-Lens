import React, { useState } from 'react';
import { Badge, Card, Col, Row, Space, Spin, Table, Tag, Tooltip, Typography } from 'antd';
import { FireOutlined } from '@ant-design/icons';
import { apiFetch, fmtNum, fmtPct, pctColor } from '../../api';
import { StockHoverMiniChart } from '../../components/StockHoverMiniChart';

const { Text } = Typography;

interface ReviewIndustryPanelProps {
  mainThemes: any[];
  topInds: any[];
}

export const ReviewIndustryPanel: React.FC<ReviewIndustryPanelProps> = ({ mainThemes, topInds }) => {
  const [indStocksMap, setIndStocksMap] = useState<
    Record<string, { loading: boolean; items: any[]; error?: string }>
  >({});

  const handleExpandIndustry = async (expanded: boolean, record: any) => {
    if (!expanded || !record?.name) return;
    const nm = record.name;
    if (indStocksMap[nm] && (indStocksMap[nm].items.length > 0 || indStocksMap[nm].loading)) return;
    setIndStocksMap((prev) => ({ ...prev, [nm]: { loading: true, items: [] } }));
    try {
      const res = await apiFetch(`/api/review/industry-stocks?name=${encodeURIComponent(nm)}&limit=30`);
      setIndStocksMap((prev) => ({
        ...prev,
        [nm]: { loading: false, items: res.items || [], error: res.error },
      }));
    } catch (e: any) {
      setIndStocksMap((prev) => ({
        ...prev,
        [nm]: { loading: false, items: [], error: e.message || '加载成分股失败' },
      }));
    }
  };

  return (
    <Card
      size="small"
      title={
        <Space>
          <FireOutlined style={{ color: '#cf1322' }} />
          <span>③ 领涨主线与板块结构</span>
        </Space>
      }
    >
      <Row gutter={[8, 8]} style={{ marginBottom: 10 }}>
        {(mainThemes || []).slice(0, 4).map((th: any, idx: number) => (
          <Col span={12} key={th.name}>
            <div style={{ padding: '6px 8px', background: '#fffaf8', borderLeft: '3px solid #cf1322', borderRadius: 6 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5 }}>
                <Text strong>
                  <Badge count={idx + 1} size="small" style={{ backgroundColor: '#cf1322', marginRight: 4 }} />
                  {th.name}
                </Text>
                <span style={{ color: pctColor(th.pct), fontWeight: 700 }}>{fmtPct(th.pct)}</span>
              </div>
              <div style={{ fontSize: 11.5, color: '#64748b', marginTop: 2 }}>
                {th.zt_count ? `${th.zt_count}涨停 · ` : ''}
                {th.leader ? `领涨 ${th.leader}` : ''}
              </div>
            </div>
          </Col>
        ))}
      </Row>
      <div style={{ fontSize: 11.5, color: '#64748b', marginBottom: 4 }}>
        点击左侧「+」展开行业成分股（可上下滑动，悬停个股看分时）
      </div>
      <Table
        size="small"
        rowKey="name"
        pagination={false}
        dataSource={(topInds || []).slice(0, 8)}
        expandable={{
          onExpand: handleExpandIndustry,
          expandedRowRender: (record: any) => {
            const st = indStocksMap[record.name];
            if (!st || st.loading) {
              return (
                <div style={{ padding: '12px 0', textAlign: 'center' }}>
                  <Spin size="small" tip="加载成分股..." />
                </div>
              );
            }
            if (!st.items.length) {
              return <Text type="secondary" style={{ fontSize: 12 }}>{st.error || '暂无成分股数据'}</Text>;
            }
            return (
              <div style={{ maxHeight: 220, overflowY: 'auto', paddingRight: 4 }}>
                {st.items.map((item: any) => (
                  <div
                    key={item.code}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      padding: '4px 6px',
                      borderBottom: '1px dashed #e2e8f0',
                      fontSize: 12,
                    }}
                  >
                    <Space size={6}>
                      <StockHoverMiniChart code={item.code} name={item.name}>
                        <b style={{ color: '#1d4ed8' }}>{item.name}</b>
                      </StockHoverMiniChart>
                      <Text type="secondary" style={{ fontSize: 11 }}>{item.code}</Text>
                    </Space>
                    <Space size={10}>
                      <span>{fmtNum(item.price, 2)}</span>
                      <b style={{ color: pctColor(item.pct), minWidth: 54, textAlign: 'right', display: 'inline-block' }}>
                        {fmtPct(item.pct)}
                      </b>
                      <Text type="secondary" style={{ fontSize: 11, minWidth: 48, textAlign: 'right', display: 'inline-block' }}>
                        {item.amount_yi ? `${item.amount_yi}亿` : '--'}
                      </Text>
                    </Space>
                  </div>
                ))}
              </div>
            );
          },
        }}
        columns={[
          {
            title: '领涨行业（同花顺）',
            dataIndex: 'name',
            render: (t: string, r: any) => (
              <Space direction="vertical" size={2}>
                <b>{t}</b>
                {r.persistence_tag && (
                  <Tag color={r.persistence_color || 'default'} style={{ fontSize: 10.5, margin: 0, lineHeight: '16px', padding: '0 4px' }}>
                    {r.persistence_tag}
                  </Tag>
                )}
              </Space>
            ),
          },
          {
            title: '近5日持续性热力',
            dataIndex: 'days_5d',
            align: 'center',
            render: (days: any[]) => {
              if (!Array.isArray(days) || days.length === 0) return <Text type="secondary" style={{ fontSize: 11 }}>--</Text>;
              return (
                <Space size={3}>
                  {days.map((d: any, i: number) => {
                    const p = Number(d.pct || 0);
                    const bg =
                      p >= 2.0
                        ? '#cf1322'
                        : p > 0.05
                        ? '#ff7875'
                        : p <= -2.0
                        ? '#15803d'
                        : p < -0.05
                        ? '#86efac'
                        : '#cbd5e1';
                    return (
                      <Tooltip key={i} title={`${d.full_date || d.date}：${fmtPct(p)}${d.amount_yi ? ` · 成交${d.amount_yi}亿` : ''}`}>
                        <span
                          style={{
                            display: 'inline-block',
                            width: 13,
                            height: 16,
                            borderRadius: 3,
                            background: bg,
                            border: i === days.length - 1 ? '1.5px solid #0f172a' : 'none',
                            cursor: 'pointer',
                          }}
                        />
                      </Tooltip>
                    );
                  })}
                </Space>
              );
            },
          },
          { title: '今日涨幅', dataIndex: 'pct', align: 'right', render: (v: number) => <b style={{ color: pctColor(v) }}>{fmtPct(v)}</b> },
          { title: '净流入(亿)', dataIndex: 'net_inflow_yi', align: 'right', render: (v: number) => (v !== null ? `${v > 0 ? '+' : ''}${v}` : '--') },
        ]}
      />
    </Card>
  );
};
