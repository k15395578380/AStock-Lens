import React from 'react';
import { Button, Card, Space, Switch, Tag, Tooltip, Typography } from 'antd';
import { CalendarOutlined, ClockCircleOutlined, HistoryOutlined, ImportOutlined } from '@ant-design/icons';

const { Text } = Typography;

export interface ActionStripNode {
  id: string;
  kind: 'apply' | 'pay' | 'listing' | 'bse_unfreeze' | 'macro' | string;
  time_window: string;
  tag: string;
  title: string;
  detail?: string;
}

export interface YesterdayHandoff {
  date: string;
  label: string;
  verdict: string;
  watch_signals: string[];
}

interface MorningActionStripProps {
  nodes: ActionStripNode[];
  includeInCard: boolean;
  onToggleIncludeInCard: (checked: boolean) => void;
  yesterdayHandoff: YesterdayHandoff | null;
  onAdoptYesterdaySignals: () => void;
}

const KIND_STYLE: Record<string, { color: string; bg: string; border: string }> = {
  pay: { color: '#b91c1c', bg: '#fef2f2', border: '#fecaca' },
  apply: { color: '#1d4ed8', bg: '#eff6ff', border: '#bfdbfe' },
  listing: { color: '#7c3aed', bg: '#f5f3ff', border: '#ddd6fe' },
  bse_unfreeze: { color: '#b45309', bg: '#fffbeb', border: '#fde68a' },
  macro: { color: '#0f766e', bg: '#f0fdfa', border: '#99f6e4' },
};

export const MorningActionStrip: React.FC<MorningActionStripProps> = ({
  nodes,
  includeInCard,
  onToggleIncludeInCard,
  yesterdayHandoff,
  onAdoptYesterdaySignals,
}) => {
  const hasNodes = nodes && nodes.length > 0;
  const hasHandoff = Boolean(yesterdayHandoff && (yesterdayHandoff.verdict || yesterdayHandoff.watch_signals?.length));

  return (
    <Card
      size="small"
      bodyStyle={{ padding: '10px 16px' }}
      style={{
        borderRadius: 10,
        borderColor: '#dbeafe',
        background: 'linear-gradient(180deg, #f8fbff 0%, #ffffff 100%)',
      }}
    >
      <Space direction="vertical" size={8} style={{ width: '100%' }}>
        {/* Row 1: 今日必做时间轴节点 */}
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <Space size={6} align="center" wrap>
            <CalendarOutlined style={{ color: '#0958d9' }} />
            <b style={{ fontSize: 13, color: '#0f172a' }}>今日必做节点</b>
            <Tag color="blue" style={{ margin: 0, fontSize: 11 }}>
              {hasNodes ? `${nodes.length} 项待办/日历` : '今日无打新缴款'}
            </Tag>
            {!hasNodes && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                今日无新股/转债申购缴款及北交解冻，账上大额闲置资金 15:00 前可衔接国债逆回购
              </Text>
            )}
          </Space>

          {hasNodes && (
            <Space size={6} align="center">
              <Text type="secondary" style={{ fontSize: 12 }}>
                同步写入晨报长卡
              </Text>
              <Switch
                size="small"
                checked={includeInCard}
                onChange={onToggleIncludeInCard}
                checkedChildren="显示"
                unCheckedChildren="隐藏"
              />
            </Space>
          )}
        </div>

        {hasNodes && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {nodes.map((node) => {
              const st = KIND_STYLE[node.kind] || KIND_STYLE.macro;
              return (
                <Tooltip key={node.id} title={node.detail || node.title} placement="top">
                  <div
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '4px 10px',
                      borderRadius: 6,
                      background: st.bg,
                      border: `1px solid ${st.border}`,
                      fontSize: 12,
                      lineHeight: 1.35,
                      maxWidth: '100%',
                    }}
                  >
                    <span
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 3,
                        fontWeight: 800,
                        fontSize: 11,
                        color: st.color,
                        fontVariantNumeric: 'tabular-nums',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      <ClockCircleOutlined style={{ fontSize: 10 }} />
                      {node.time_window}
                    </span>
                    <span style={{ color: st.color, fontWeight: 700, whiteSpace: 'nowrap' }}>[{node.tag}]</span>
                    <span
                      style={{
                        color: '#0f172a',
                        fontWeight: 600,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        maxWidth: 260,
                      }}
                    >
                      {node.title}
                    </span>
                  </div>
                </Tooltip>
              );
            })}
          </div>
        )}

        {/* Row 2: 昨日盘后路标承接 */}
        {hasHandoff && yesterdayHandoff && (
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 8,
              paddingTop: 8,
              borderTop: '1px dashed #e2e8f0',
            }}
          >
            <div style={{ flex: 1, minWidth: 260, fontSize: 12.2, lineHeight: 1.55, color: '#334155' }}>
              <Space size={6} style={{ marginRight: 6 }}>
                <HistoryOutlined style={{ color: '#6366f1' }} />
                <b style={{ color: '#312e81' }}>
                  承接昨日路标（{yesterdayHandoff.date} {yesterdayHandoff.label}）：
                </b>
              </Space>
              {yesterdayHandoff.watch_signals?.length > 0 ? (
                <span>
                  {yesterdayHandoff.watch_signals.map((sig, idx) => `${idx + 1}. ${sig}`).join(' ｜ ')}
                </span>
              ) : (
                <span>{yesterdayHandoff.verdict}</span>
              )}
            </div>
            <Button
              size="small"
              type="link"
              icon={<ImportOutlined />}
              onClick={onAdoptYesterdaySignals}
              style={{ padding: '0 4px', fontWeight: 600, flexShrink: 0 }}
            >
              一键带入今日观察
            </Button>
          </div>
        )}
      </Space>
    </Card>
  );
};
