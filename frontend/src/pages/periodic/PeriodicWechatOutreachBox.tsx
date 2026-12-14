import React, { useState } from 'react';
import { Button, Input, Segmented, Space, Tag, Typography } from 'antd';
import {
  BulbOutlined,
  CopyOutlined,
  DownOutlined,
  MessageOutlined,
  UpOutlined,
} from '@ant-design/icons';
import { copyTextWithComplianceCheck } from '../../utils/cardExport';

const { Text } = Typography;
const { TextArea } = Input;

export interface WechatOutreachData {
  vip_dm?: string;
  broadcast?: string;
  interaction_hook?: string;
}

export interface ReasoningBriefData {
  core_contradiction?: string;
  non_consensus_insight?: string;
  client_interaction_angle?: string;
  key_drivers?: string[];
}

interface PeriodicWechatOutreachBoxProps {
  metaLabel: string;
  outreach: WechatOutreachData;
  fullWechatCopy: string;
  reasoningBrief?: ReasoningBriefData;
  editing: boolean;
  onOutreachChange: (field: 'vip_dm' | 'broadcast' | 'interaction_hook', val: string) => void;
}

type OutreachMode = 'vip_dm' | 'broadcast' | 'full';

export const PeriodicWechatOutreachBox: React.FC<PeriodicWechatOutreachBoxProps> = ({
  metaLabel,
  outreach,
  fullWechatCopy,
  reasoningBrief,
  editing,
  onOutreachChange,
}) => {
  const [mode, setMode] = useState<OutreachMode>('vip_dm');
  const [showReasoning, setShowReasoning] = useState(false);

  const activeText =
    mode === 'vip_dm'
      ? outreach?.vip_dm || ''
      : mode === 'broadcast'
        ? outreach?.broadcast || ''
        : fullWechatCopy || '';

  const modeTitle =
    mode === 'vip_dm'
      ? `${metaLabel}·高净值1v1私发版`
      : mode === 'broadcast'
        ? `${metaLabel}·微信群发破冰版`
        : `${metaLabel}·微信全文版`;

  const hasReasoning = Boolean(
    reasoningBrief?.core_contradiction ||
      reasoningBrief?.non_consensus_insight ||
      reasoningBrief?.client_interaction_angle,
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginBottom: 12 }}>
      {/* 微信破冰短文首发卡片 */}
      <div
        style={{
          background: '#F0FDF4',
          border: '1px solid #BBF7D0',
          borderRadius: 8,
          padding: '10px 12px',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
            marginBottom: 8,
          }}
        >
          <Space size={6} wrap>
            <MessageOutlined style={{ color: '#15803D' }} />
            <Text strong style={{ fontSize: 12.8, color: '#14532D' }}>
              微信破冰短文（发客户促互动首选）
            </Text>
            <Segmented
              size="small"
              value={mode}
              onChange={(v) => setMode(v as OutreachMode)}
              options={[
                { label: '高净值 1v1 私发', value: 'vip_dm' },
                { label: '群发破冰版', value: 'broadcast' },
                { label: '全文版', value: 'full' },
              ]}
            />
          </Space>
          <Button
            size="small"
            type="primary"
            style={{ background: '#16A34A', borderColor: '#16A34A' }}
            icon={<CopyOutlined />}
            disabled={!activeText.trim()}
            onClick={() => copyTextWithComplianceCheck(activeText, modeTitle)}
          >
            一键复制发微信
          </Button>
        </div>

        {editing && mode !== 'full' ? (
          <TextArea
            rows={4}
            value={activeText}
            onChange={(e) => onOutreachChange(mode, e.target.value)}
            style={{ fontSize: 12.5, background: '#FFFFFF' }}
          />
        ) : (
          <div
            style={{
              background: '#FFFFFF',
              border: '1px solid #DCFCE7',
              borderRadius: 6,
              padding: '9px 11px',
              fontSize: 12.8,
              lineHeight: 1.72,
              color: '#1E293B',
              whiteSpace: 'pre-wrap',
            }}
          >
            {activeText.trim() || '点击上方「AI 深度推理并生成」后，将自动生成高净值 1v1 私发版与群发破冰版短文。'}
          </div>
        )}

        {outreach?.interaction_hook && (
          <div style={{ marginTop: 6, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <Tag color="green" style={{ margin: 0, fontSize: 11 }}>
              互动钩子
            </Tag>
            <Text style={{ fontSize: 11.8, color: '#166534' }}>{outreach.interaction_hook}</Text>
          </div>
        )}
      </div>

      {/* 内部参考：Step 1 深度推理内核（折叠，不导出到客户图/PDF） */}
      {hasReasoning && (
        <div
          style={{
            background: '#F8FAFC',
            border: '1px solid #E2E8F0',
            borderRadius: 8,
            padding: '7px 11px',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              cursor: 'pointer',
            }}
            onClick={() => setShowReasoning((v) => !v)}
          >
            <Space size={6}>
              <BulbOutlined style={{ color: '#2563EB' }} />
              <Text strong style={{ fontSize: 12, color: '#334155' }}>
                Step 1 深度推理内核（内部参考：核心矛盾与反方预期差）
              </Text>
            </Space>
            <Button type="text" size="small" icon={showReasoning ? <UpOutlined /> : <DownOutlined />}>
              {showReasoning ? '收起' : '展开核查'}
            </Button>
          </div>
          {showReasoning && (
            <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 5, fontSize: 12, color: '#334155', lineHeight: 1.62 }}>
              {reasoningBrief?.core_contradiction && (
                <div>
                  <Text strong style={{ color: '#0F172A' }}>核心矛盾：</Text>
                  {reasoningBrief.core_contradiction}
                </div>
              )}
              {reasoningBrief?.non_consensus_insight && (
                <div>
                  <Text strong style={{ color: '#B45309' }}>反方预期差：</Text>
                  {reasoningBrief.non_consensus_insight}
                </div>
              )}
              {reasoningBrief?.client_interaction_angle && (
                <div>
                  <Text strong style={{ color: '#15803D' }}>高净值互动切入角：</Text>
                  {reasoningBrief.client_interaction_angle}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
