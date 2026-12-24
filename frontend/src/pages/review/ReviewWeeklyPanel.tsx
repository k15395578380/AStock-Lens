import React, { useEffect, useState } from 'react';
import { Alert, Button, Card, Col, Empty, Input, Row, Space, Spin, Statistic, Table, Tag, Typography, message } from 'antd';
import { CalendarOutlined, CopyOutlined, ReloadOutlined } from '@ant-design/icons';
import { apiFetch, fmtPct, pctColor } from '../../api';
import { StyleSampleActions } from '../../components/StyleSampleActions';
import { copyTextWithComplianceCheck } from '../../utils/cardExport';

const { Text } = Typography;

export const ReviewWeeklyPanel: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState<any>(null);
  const [weeklyDraft, setWeeklyDraft] = useState<string>('');

  const loadWeekly = async (force = false) => {
    setLoading(true);
    try {
      const res = await apiFetch(`/api/review/weekly?force=${force ? 'true' : 'false'}`);
      setData(res);
      setWeeklyDraft(res?.weekly_wechat_copy || '');
    } catch (e: any) {
      message.warning(e.message || '加载周度复盘与日历失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadWeekly(false);
  }, []);

  if (loading && !data) {
    return (
      <div style={{ textAlign: 'center', padding: '60px 0' }}>
        <Spin size="large" tip="正在聚合近 5 个交易日宽基周表现、同花顺行业周排行与下周重磅财经日历..." />
      </div>
    );
  }

  if (!data?.available) {
    return <Empty description="暂无周度汇总数据" />;
  }

  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      <Card
        size="small"
        title={
          <Space wrap>
            <CalendarOutlined style={{ color: '#1677ff' }} />
            <b>📅 近 5 个交易日周度复盘 & 下周重磅日历（{data.period_start} ~ {data.period_end}）</b>
            <Tag color="geekblue">周末/长假对客周报专席</Tag>
          </Space>
        }
        extra={
          <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => loadWeekly(true)}>
            重新汇总周报
          </Button>
        }
      >
        <Row gutter={[12, 12]}>
          {(data.indices_weekly || []).map((idx: any) => (
            <Col xs={12} sm={8} md={4} key={idx.symbol}>
              <Card size="small" bodyStyle={{ padding: '10px 12px' }} style={{ background: '#f8fafc' }}>
                <div style={{ fontSize: 12, color: '#475569', fontWeight: 600 }}>{idx.name}</div>
                <div style={{ fontSize: 17, fontWeight: 800, color: pctColor(idx.week_pct), marginTop: 2 }}>
                  {fmtPct(idx.week_pct)}
                </div>
                <div style={{ fontSize: 11.5, color: '#64748b' }}>收 {idx.close}</div>
              </Card>
            </Col>
          ))}
          <Col xs={12} sm={8} md={4}>
            <Card size="small" bodyStyle={{ padding: '10px 12px' }} style={{ background: '#fffbeb', borderColor: '#fde68a' }}>
              <Statistic
                title={<span style={{ fontSize: 12 }}>5日日均成交额</span>}
                value={data.avg_turnover_5d_yi ?? '--'}
                suffix="亿"
                valueStyle={{ fontSize: 16, fontWeight: 800 }}
              />
              {data.avg_turnover_diff_pct !== null && data.avg_turnover_diff_pct !== undefined && (
                <div style={{ fontSize: 11.5, color: pctColor(data.avg_turnover_diff_pct) }}>
                  较前周 {fmtPct(data.avg_turnover_diff_pct, 1)}
                </div>
              )}
            </Card>
          </Col>
        </Row>
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={13}>
          <Space direction="vertical" size={14} style={{ width: '100%' }}>
            <Card size="small" title="🔥 同花顺行业近 5 日累计强弱对照">
              <Row gutter={12}>
                <Col span={12}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: '#cf1322', marginBottom: 6 }}>5日累计领涨 TOP5</div>
                  {(data.industry_5d_top || []).map((b: any, i: number) => (
                    <div key={b.name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, padding: '4px 0', borderBottom: '1px dashed #f1f5f9' }}>
                      <span>{i + 1}. <b>{b.name}</b> <Text type="secondary" style={{ fontSize: 11 }}>({b.up_days}/5阳)</Text></span>
                      <b style={{ color: '#cf1322' }}>{fmtPct(b.week_pct)}</b>
                    </div>
                  ))}
                </Col>
                <Col span={12}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: '#15803d', marginBottom: 6 }}>5日相对回调 TOP5</div>
                  {(data.industry_5d_bottom || []).map((b: any, i: number) => (
                    <div key={b.name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, padding: '4px 0', borderBottom: '1px dashed #f1f5f9' }}>
                      <span>{i + 1}. <b>{b.name}</b></span>
                      <b style={{ color: '#15803d' }}>{fmtPct(b.week_pct)}</b>
                    </div>
                  ))}
                </Col>
              </Row>
              <div style={{ marginTop: 10, fontSize: 12, color: '#334155', background: '#f8fafc', padding: '6px 10px', borderRadius: 6 }}>
                📊 {data.etf_week_note}
              </div>
            </Card>

            <Card size="small" title="🗓️ 未来 7~8 天重磅宏观与财经日历（中美欧日核心指标）">
              <Table
                size="small"
                rowKey={(r: any, idx?: number) => `${r.date}_${r.event}_${idx}`}
                pagination={{ pageSize: 8 }}
                dataSource={data.upcoming_calendar || []}
                locale={{ emptyText: '未来一周暂无已披露的一级宏观指标节点' }}
                columns={[
                  {
                    title: '日期',
                    dataIndex: 'date',
                    width: 115,
                    render: (d: string, r: any) => <span>{d.slice(5)} <Tag style={{ marginLeft: 2, fontSize: 10.5 }}>周{r.weekday}</Tag></span>,
                  },
                  { title: '时间', dataIndex: 'time', width: 65 },
                  { title: '地区', dataIndex: 'region', width: 70 },
                  { title: '重磅事件 / 经济指标', dataIndex: 'event', render: (t: string) => <b>{t}</b> },
                  {
                    title: '预期 / 前值',
                    width: 125,
                    render: (_: any, r: any) => (
                      <Text type="secondary" style={{ fontSize: 11.5 }}>
                        {r.expected || '--'} / {r.previous || '--'}
                      </Text>
                    ),
                  },
                ]}
              />
            </Card>
          </Space>
        </Col>

        <Col xs={24} lg={11}>
          <Card size="small" title="📱 对客《周度复盘与下周日历》一键复制微信稿">
            <Space direction="vertical" size={10} style={{ width: '100%' }}>
              <Alert
                type="success"
                showIcon
                message="已自动聚合周度宽基、量能中枢、同花顺周领涨板块与下周日历，周末可直接发给客户"
                action={
                  <Space size={6}>
                    <StyleSampleActions sceneType="周报展望" currentContent={weeklyDraft} />
                    <Button
                      size="small"
                      type="primary"
                      icon={<CopyOutlined />}
                      onClick={() => copyTextWithComplianceCheck(weeklyDraft, '对客周度复盘与日历', data)}
                    >
                      复制周报
                    </Button>
                  </Space>
                }
              />
              <Input.TextArea
                rows={18}
                value={weeklyDraft}
                onChange={(e) => setWeeklyDraft(e.target.value)}
                style={{ fontSize: 13.5, lineHeight: 1.7 }}
              />
            </Space>
          </Card>
        </Col>
      </Row>
    </Space>
  );
};
