import React from 'react';
import { Card, Empty, Space, Tag, Typography } from 'antd';
import { StockHoverMiniChart } from '../../components/StockHoverMiniChart';

const { Text } = Typography;

export const ReviewLadderPanel: React.FC<{ ladder: any[] }> = ({ ladder }) => {
  return (
    <Card
      size="small"
      title="⑤ 涨停阶梯（板块与涨停原因）"
      extra={<Text type="secondary" style={{ fontSize: 11.5 }}>悬停个股看分时</Text>}
    >
      {(ladder || []).length === 0 ? (
        <Empty description="当日暂无连板数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          {ladder.slice(0, 5).map((tier: any) => (
            <div
              key={tier.streak}
              style={{
                padding: '7px 9px',
                background: tier.streak >= 3 ? '#fff2f0' : '#f8fafc',
                borderRadius: 6,
                border: '1px solid #e2e8f0',
              }}
            >
              <div style={{ marginBottom: 6, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <Space size={4}>
                  <Tag color={tier.streak >= 3 ? 'red' : tier.streak === 2 ? 'orange' : 'blue'} style={{ margin: 0 }}>
                    {tier.label}
                  </Tag>
                  <Text type="secondary" style={{ fontSize: 11.5 }}>共 {tier.total_count} 家</Text>
                </Space>
              </div>
              <div style={{ maxHeight: 190, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 5 }}>
                {(tier.stocks || []).slice(0, 15).map((st: any) => (
                  <div
                    key={st.code}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 6,
                      padding: '4px 6px',
                      background: '#ffffff',
                      borderRadius: 5,
                      border: '1px solid #f1f5f9',
                      fontSize: 12,
                    }}
                  >
                    <Space size={4} wrap>
                      <StockHoverMiniChart code={st.code} name={st.name}>
                        <b style={{ color: '#0f172a' }}>{st.name}</b>
                      </StockHoverMiniChart>
                      {st.board_tag !== '10cm' && (
                        <Tag color="red" style={{ margin: 0, fontSize: 10, lineHeight: '15px', padding: '0 4px' }}>
                          {st.board_tag}
                        </Tag>
                      )}
                      <Tag color="geekblue" style={{ margin: 0, fontSize: 10.5, lineHeight: '16px', padding: '0 5px' }}>
                        {st.industry || '综合'}
                      </Tag>
                    </Space>
                    <Text type="secondary" ellipsis style={{ fontSize: 11, maxWidth: 165 }} title={st.zt_reason}>
                      {st.zt_reason || (st.first_seal && st.first_seal !== '--' ? `${st.first_seal.slice(0, 5)}首封` : '板块联动')}
                    </Text>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </Space>
      )}
    </Card>
  );
};
