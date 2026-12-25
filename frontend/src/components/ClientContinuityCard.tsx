import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Card,
  Col,
  Empty,
  Row,
  Space,
  Spin,
  Tag,
  Timeline,
  Typography,
  message,
} from 'antd';
import {
  CheckCircleOutlined,
  CopyOutlined,
  HistoryOutlined,
  MessageOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { apiFetch, fmtPct, pctColor } from '../api';

const { Text } = Typography;

interface BriefPoint {
  title: string;
  text: string;
}

interface TimelineNode {
  date: string;
  phase: string;
  headline: string;
  verdict: string;
  watch_signals: string[];
  sh_pct?: number | null;
  turnover_yi?: number | null;
  status_tag: string;
  status_color: string;
  continuity_note: string;
}

interface ContinuityPayload {
  ok: boolean;
  trade_date: string;
  updated_at: string;
  continuity_badge: string;
  today_plain_brief: {
    one_liner: string;
    cycle_phase: string;
    continuity_intro: string;
    three_points: BriefPoint[];
    copy_text: string;
    compliance_ok: boolean;
  };
  continuity_timeline: TimelineNode[];
}

interface Props {
  showCopyButton?: boolean;
}

export const ClientContinuityCard: React.FC<Props> = ({ showCopyButton = true }) => {
  const [data, setData] = useState<ContinuityPayload | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (force = false) => {
    setLoading(true);
    try {
      const res = await apiFetch<ContinuityPayload>(
        `/api/client/continuity-brief${force ? '?force=true' : ''}`,
      );
      if (res?.ok) setData(res);
    } catch {
      // 静默降级
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
  }, [load]);

  const handleCopy = async () => {
    const txt = data?.today_plain_brief?.copy_text;
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      message.success('已复制「人话三句话」对客版，可直接粘贴发送');
    } catch {
      message.info('当前浏览器不支持自动复制，请手动选择文本');
    }
  };

  const brief = data?.today_plain_brief;
  const timeline = data?.continuity_timeline || [];

  return (
    <Card
      size="small"
      style={{ borderColor: '#bfdbfe' }}
      title={
        <Space size={8} wrap>
          <MessageOutlined style={{ color: '#1d4ed8' }} />
          <span>今日人话速览 · 观点连续性追踪</span>
          {data?.continuity_badge && (
            <Tag color="blue" style={{ margin: 0 }}>{data.continuity_badge}</Tag>
          )}
          {brief?.compliance_ok && (
            <Tag icon={<CheckCircleOutlined />} color="green" style={{ margin: 0 }}>
              合规已检 · 无黑话
            </Tag>
          )}
        </Space>
      }
      extra={
        <Space size={6}>
          {showCopyButton && brief?.copy_text && (
            <Button size="small" type="primary" icon={<CopyOutlined />} onClick={handleCopy}>
              一键复制人话版
            </Button>
          )}
          <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => load(true)} />
        </Space>
      }
    >
      <Spin spinning={loading && !data}>
        {!brief ? (
          <Empty description="正在整理今日人话观点..." />
        ) : (
          <Row gutter={[16, 12]}>
            {/* 左侧：今日人话三句话（15秒读完） */}
            <Col xs={24} lg={13}>
              <Space direction="vertical" size={10} style={{ width: '100%' }}>
                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 8,
                    background: 'linear-gradient(90deg, rgba(29,78,216,0.08), rgba(14,165,233,0.04))',
                    border: '1px solid #bfdbfe',
                  }}
                >
                  <div style={{ fontSize: 11.5, color: '#1d4ed8', fontWeight: 700, marginBottom: 4 }}>
                    一句话定调 · {data?.trade_date}
                  </div>
                  <Text strong style={{ fontSize: 15, color: '#0f172a' }}>
                    {brief.one_liner}
                  </Text>
                </div>

                {(brief.three_points || []).map((pt, idx) => (
                  <div
                    key={idx}
                    style={{
                      padding: '8px 12px',
                      borderRadius: 8,
                      background: '#f8fafc',
                      border: '1px solid #e2e8f0',
                    }}
                  >
                    <div style={{ fontSize: 12, fontWeight: 700, color: '#334155', marginBottom: 3 }}>
                      {idx + 1}. {pt.title}
                    </div>
                    <div style={{ fontSize: 13.5, color: '#0f172a', lineHeight: 1.55 }}>
                      {pt.text}
                    </div>
                  </div>
                ))}

                <div style={{ fontSize: 12, color: '#475569', paddingLeft: 4 }}>
                  <HistoryOutlined style={{ marginRight: 6, color: '#2563eb' }} />
                  {brief.continuity_intro}
                </div>
              </Space>
            </Col>

            {/* 右侧：近 5 日观点连续性追踪轴 */}
            <Col xs={24} lg={11}>
              <div
                style={{
                  padding: '10px 14px',
                  borderRadius: 8,
                  background: '#fafbfc',
                  border: '1px solid #e2e8f0',
                  height: '100%',
                }}
              >
                <div style={{ fontSize: 12.5, fontWeight: 700, color: '#0f172a', marginBottom: 10 }}>
                  近 5 个交易日观点台账（不改口、可回溯）
                </div>
                {timeline.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无历史留档，完成一次早报或复盘后自动记录" />
                ) : (
                  <Timeline
                    items={timeline.map((node) => ({
                      color: node.status_color === 'orange' ? 'orange' : node.status_color === 'green' ? 'green' : 'blue',
                      children: (
                        <div style={{ paddingBottom: 4 }}>
                          <Space size={6} wrap style={{ marginBottom: 3 }}>
                            <Text strong style={{ fontSize: 12.5 }}>{node.date}</Text>
                            <Tag color={node.status_color} style={{ margin: 0, fontSize: 11 }}>
                              {node.status_tag}
                            </Tag>
                            {node.sh_pct != null && (
                              <Text style={{ fontSize: 11.5, color: pctColor(node.sh_pct) }}>
                                沪指 {fmtPct(node.sh_pct)}
                              </Text>
                            )}
                          </Space>
                          <div style={{ fontSize: 12.5, color: '#0f172a', fontWeight: 600 }}>
                            {node.headline}
                          </div>
                          <div style={{ fontSize: 11.5, color: '#64748b', marginTop: 2 }}>
                            {node.continuity_note}
                          </div>
                        </div>
                      ),
                    }))}
                  />
                )}
              </div>
            </Col>
          </Row>
        )}
      </Spin>
    </Card>
  );
};
