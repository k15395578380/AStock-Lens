import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Card,
  Col,
  Empty,
  Progress,
  Row,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import {
  FireOutlined,
  PlusOutlined,
  ReloadOutlined,
  RadarChartOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { apiFetch, fmtPct, pctColor } from '../api';
import { StockHoverMiniChart } from './StockHoverMiniChart';

const { Text } = Typography;

interface LadderLeader {
  code: string;
  name: string;
  boards: number;
  industry?: string;
  pct?: number | null;
  price?: number | null;
  amount_yi?: number | null;
  reason?: string;
}

interface LadderTier {
  tier: string;
  count: number;
  leaders: LadderLeader[];
}

interface MainFundRow {
  code: string;
  name: string;
  price?: number | null;
  pct?: number | null;
  main_net_inflow_yi?: number | null;
  main_net_ratio_pct?: number | null;
}

interface TapeChangeRow {
  time: string;
  code: string;
  name: string;
  signal: string;
  color: string;
  info?: string;
}

interface TapeRadarPayload {
  ok: boolean;
  trade_date: string;
  updated_at: string;
  sentiment: {
    cycle_phase: string;
    cycle_score: number;
    cycle_color: string;
    plain_summary: string;
    limit_up_count: number;
    limit_down_count: number;
    broken_count: number;
    seal_rate_pct?: number | null;
    max_height: number;
    prev_zt_count: number;
    prev_zt_avg_pct?: number | null;
    prev_zt_red_rate_pct?: number | null;
    ladder: LadderTier[];
  };
  main_fund_top: MainFundRow[];
  tape_changes: TapeChangeRow[];
}

interface Props {
  watchlistCodes?: Set<string>;
  onAddWatchlist?: (code: string, name?: string) => void;
  compact?: boolean;
}

export const TapeSentimentRadarCard: React.FC<Props> = ({
  watchlistCodes,
  onAddWatchlist,
  compact = false,
}) => {
  const navigate = useNavigate();
  const [data, setData] = useState<TapeRadarPayload | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (force = false) => {
    setLoading(true);
    try {
      const res = await apiFetch<TapeRadarPayload>(`/api/client/tape-radar${force ? '?force=true' : ''}`);
      if (res?.ok) setData(res);
    } catch {
      // 静默降级，不阻塞看盘主页
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
  }, [load]);

  const sent = data?.sentiment;

  const fundColumns = [
    {
      title: '标的',
      key: 'name',
      width: 150,
      render: (_: any, r: MainFundRow) => (
        <StockHoverMiniChart code={r.code} name={r.name}>
          <Space size={4}>
            <Text strong style={{ fontSize: 13 }}>{r.name}</Text>
            <Text type="secondary" style={{ fontSize: 11 }}>{r.code}</Text>
          </Space>
        </StockHoverMiniChart>
      ),
    },
    {
      title: '现价',
      dataIndex: 'price',
      width: 72,
      align: 'right' as const,
      render: (v: number | null) => (v != null ? v.toFixed(2) : '--'),
    },
    {
      title: '涨跌幅',
      dataIndex: 'pct',
      width: 82,
      align: 'right' as const,
      render: (v: number | null) => (
        <Text strong style={{ color: pctColor(v) }}>{fmtPct(v)}</Text>
      ),
    },
    {
      title: '主力净流入',
      dataIndex: 'main_net_inflow_yi',
      width: 100,
      align: 'right' as const,
      render: (v: number | null) => (
        <Text strong style={{ color: v != null && v > 0 ? '#C92A2A' : '#18794E' }}>
          {v != null ? `${v > 0 ? '+' : ''}${v.toFixed(2)}亿` : '--'}
        </Text>
      ),
    },
    {
      title: '净占比',
      dataIndex: 'main_net_ratio_pct',
      width: 80,
      align: 'right' as const,
      render: (v: number | null) => (v != null ? `${v.toFixed(1)}%` : '--'),
    },
    {
      title: '操作',
      key: 'ops',
      width: 120,
      align: 'right' as const,
      render: (_: any, r: MainFundRow) => {
        const inWatch = watchlistCodes?.has(r.code);
        return (
          <Space size={4}>
            {onAddWatchlist && (
              <Button
                size="small"
                type={inWatch ? 'default' : 'primary'}
                ghost={!inWatch}
                disabled={inWatch}
                icon={<PlusOutlined />}
                onClick={() => onAddWatchlist(r.code, r.name)}
              >
                {inWatch ? '已加' : '自选'}
              </Button>
            )}
            <Tooltip title="大师白盒体检">
              <Button
                size="small"
                icon={<SearchOutlined />}
                onClick={() => navigate(`/stock-research?codes=${encodeURIComponent(r.code)}`)}
              />
            </Tooltip>
          </Space>
        );
      },
    },
  ];

  return (
    <Card
      size="small"
      title={
        <Space size={8} wrap>
          <FireOutlined style={{ color: '#d97706' }} />
          <span>短线情绪周期与盘口异动生态</span>
          <Tag color="gold" style={{ margin: 0 }}>开盘啦 · 同花顺 · 东财同口径</Tag>
          {sent && (
            <Tag color={sent.cycle_color} style={{ margin: 0, fontWeight: 700 }}>
              {sent.cycle_phase} · {sent.cycle_score}分
            </Tag>
          )}
        </Space>
      }
      extra={
        <Space size={8}>
          {data?.updated_at && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              {data.trade_date} {data.updated_at}
            </Text>
          )}
          <Button
            size="small"
            icon={<ReloadOutlined />}
            loading={loading}
            onClick={() => load(true)}
          >
            刷新盘口
          </Button>
        </Space>
      }
    >
      <Spin spinning={loading && !data}>
        {!sent ? (
          <Empty description="正在同步涨停生态与盘口异动数据..." />
        ) : (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {/* 一句话人话定调 + 情绪温度条 */}
            <div
              style={{
                padding: '10px 14px',
                borderRadius: 8,
                background: 'linear-gradient(90deg, rgba(217,119,6,0.08), rgba(37,99,235,0.04))',
                border: '1px solid rgba(217,119,6,0.22)',
              }}
            >
              <Row gutter={[12, 8]} align="middle">
                <Col xs={24} md={18}>
                  <Text strong style={{ fontSize: 13.5, color: '#0f172a' }}>
                    {sent.plain_summary}
                  </Text>
                </Col>
                <Col xs={24} md={6}>
                  <div style={{ fontSize: 11, color: '#64748b', marginBottom: 2 }}>
                    短线情绪温度（{sent.cycle_score}/100）
                  </div>
                  <Progress
                    percent={sent.cycle_score}
                    showInfo={false}
                    strokeColor={sent.cycle_color}
                    size="small"
                  />
                </Col>
              </Row>
            </div>

            {/* 核心 6 格指标卡（开盘啦口径） */}
            <Row gutter={[10, 10]}>
              <Col xs={12} sm={8} md={4}>
                <div style={{ padding: '8px 10px', borderRadius: 8, background: '#fff5f5', border: '1px solid #fecaca' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>涨停家数</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#C92A2A' }}>{sent.limit_up_count}</div>
                </div>
              </Col>
              <Col xs={12} sm={8} md={4}>
                <div style={{ padding: '8px 10px', borderRadius: 8, background: '#f0fdf4', border: '1px solid #bbf7d0' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>跌停家数</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#18794E' }}>{sent.limit_down_count}</div>
                </div>
              </Col>
              <Col xs={12} sm={8} md={4}>
                <div style={{ padding: '8px 10px', borderRadius: 8, background: '#fffbeb', border: '1px solid #fde68a' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>炸板 / 封板率</div>
                  <div style={{ fontSize: 17, fontWeight: 800, color: '#b45309' }}>
                    {sent.broken_count}家 · {sent.seal_rate_pct != null ? `${sent.seal_rate_pct}%` : '--'}
                  </div>
                </div>
              </Col>
              <Col xs={12} sm={8} md={4}>
                <div style={{ padding: '8px 10px', borderRadius: 8, background: '#eff6ff', border: '1px solid #bfdbfe' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>最高连板高度</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#1d4ed8' }}>
                    {sent.max_height > 0 ? `${sent.max_height}板` : '--'}
                  </div>
                </div>
              </Col>
              <Col xs={12} sm={8} md={4}>
                <div style={{ padding: '8px 10px', borderRadius: 8, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>昨涨停今日溢价</div>
                  <div style={{ fontSize: 18, fontWeight: 800, color: pctColor(sent.prev_zt_avg_pct) }}>
                    {fmtPct(sent.prev_zt_avg_pct)}
                  </div>
                </div>
              </Col>
              <Col xs={12} sm={8} md={4}>
                <div style={{ padding: '8px 10px', borderRadius: 8, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
                  <div style={{ fontSize: 11, color: '#64748b' }}>昨涨停红盘率</div>
                  <div style={{ fontSize: 18, fontWeight: 800, color: '#0f172a' }}>
                    {sent.prev_zt_red_rate_pct != null ? `${sent.prev_zt_red_rate_pct}%` : '--'}
                  </div>
                </div>
              </Col>
            </Row>

            {/* 三大实盘子页签：连板梯队 / 主力资金流 / 盘口异动雷达 */}
            <Tabs
              size="small"
              items={[
                {
                  key: 'ladder',
                  label: `🪜 连板梯队（${sent.limit_up_count}）`,
                  children: (
                    <Row gutter={[10, 10]}>
                      {(sent.ladder || []).map((tier) => (
                        <Col xs={24} sm={12} lg={6} key={tier.tier}>
                          <Card
                            size="small"
                            styles={{ body: { padding: 10 } }}
                            title={
                              <Space size={6}>
                                <Tag color={tier.tier === '4板+' ? 'red' : tier.tier === '3板' ? 'volcano' : tier.tier === '2板' ? 'orange' : 'blue'} style={{ margin: 0 }}>
                                  {tier.tier}
                                </Tag>
                                <Text type="secondary" style={{ fontSize: 12 }}>{tier.count} 家</Text>
                              </Space>
                            }
                          >
                            {tier.leaders.length === 0 ? (
                              <Text type="secondary" style={{ fontSize: 12 }}>当前暂无该梯队标的</Text>
                            ) : (
                              <Space direction="vertical" size={6} style={{ width: '100%' }}>
                                {tier.leaders.map((st) => (
                                  <div
                                    key={st.code}
                                    style={{
                                      display: 'flex',
                                      justifyContent: 'space-between',
                                      alignItems: 'center',
                                      padding: '4px 6px',
                                      borderRadius: 6,
                                      background: '#f8fafc',
                                    }}
                                  >
                                    <StockHoverMiniChart code={st.code} name={st.name}>
                                      <div style={{ cursor: 'pointer' }}>
                                        <Text strong style={{ fontSize: 12.5 }}>{st.name}</Text>
                                        <Text type="secondary" style={{ fontSize: 11, marginLeft: 4 }}>
                                          {st.boards}板
                                        </Text>
                                        {st.industry && (
                                          <div style={{ fontSize: 10.5, color: '#64748b' }}>{st.industry}</div>
                                        )}
                                      </div>
                                    </StockHoverMiniChart>
                                    <Space size={4}>
                                      {onAddWatchlist && !watchlistCodes?.has(st.code) && (
                                        <Button
                                          size="small"
                                          type="text"
                                          icon={<PlusOutlined />}
                                          onClick={() => onAddWatchlist(st.code, st.name)}
                                        />
                                      )}
                                      <Button
                                        size="small"
                                        type="link"
                                        style={{ padding: 0, fontSize: 11 }}
                                        onClick={() => navigate(`/stock-research?codes=${encodeURIComponent(st.code)}`)}
                                      >
                                        体检
                                      </Button>
                                    </Space>
                                  </div>
                                ))}
                              </Space>
                            )}
                          </Card>
                        </Col>
                      ))}
                    </Row>
                  ),
                },
                {
                  key: 'fund_flow',
                  label: `💰 主力净流入 Top ${data?.main_fund_top?.length || 0}`,
                  children: (
                    <Table
                      rowKey="code"
                      size="small"
                      pagination={false}
                      scroll={{ x: 580 }}
                      columns={fundColumns}
                      dataSource={compact ? (data?.main_fund_top || []).slice(0, 8) : (data?.main_fund_top || [])}
                      locale={{ emptyText: <Empty description="暂无主力资金净流入数据" /> }}
                    />
                  ),
                },
                {
                  key: 'changes',
                  label: (
                    <span>
                      <RadarChartOutlined /> 盘口异动雷达（{data?.tape_changes?.length || 0}）
                    </span>
                  ),
                  children: (data?.tape_changes || []).length === 0 ? (
                    <Empty description="非交易时段或当前暂无最新盘口异动推送" />
                  ) : (
                    <div style={{ maxHeight: 280, overflowY: 'auto' }}>
                      <Space direction="vertical" size={6} style={{ width: '100%' }}>
                        {(data?.tape_changes || []).map((c, idx) => (
                          <div
                            key={`${c.code}-${c.time}-${idx}`}
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              padding: '6px 10px',
                              borderRadius: 6,
                              background: '#f8fafc',
                              border: '1px solid #f1f5f9',
                            }}
                          >
                            <Space size={8} wrap>
                              <Text type="secondary" style={{ fontSize: 12, fontFamily: 'monospace' }}>
                                {c.time || '--:--'}
                              </Text>
                              <Tag color={c.color} style={{ margin: 0 }}>{c.signal}</Tag>
                              <StockHoverMiniChart code={c.code} name={c.name}>
                                <Text strong style={{ fontSize: 13 }}>{c.name}</Text>
                                <Text type="secondary" style={{ fontSize: 11, marginLeft: 4 }}>{c.code}</Text>
                              </StockHoverMiniChart>
                              {c.info && (
                                <Text type="secondary" style={{ fontSize: 11.5 }}>{c.info}</Text>
                              )}
                            </Space>
                            <Space size={4}>
                              {onAddWatchlist && !watchlistCodes?.has(c.code) && (
                                <Button
                                  size="small"
                                  type="text"
                                  icon={<PlusOutlined />}
                                  onClick={() => onAddWatchlist(c.code, c.name)}
                                />
                              )}
                              <Button
                                size="small"
                                type="link"
                                style={{ padding: 0, fontSize: 12 }}
                                onClick={() => navigate(`/stock-research?codes=${encodeURIComponent(c.code)}`)}
                              >
                                体检
                              </Button>
                            </Space>
                          </div>
                        ))}
                      </Space>
                    </div>
                  ),
                },
              ]}
            />
          </Space>
        )}
      </Spin>
    </Card>
  );
};
