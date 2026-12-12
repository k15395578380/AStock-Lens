import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Drawer,
  Input,
  Segmented,
  Space,
  Spin,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  CheckCircleOutlined,
  CopyOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../api';

const { Text, Paragraph } = Typography;

export type MultiChannelScene = 'morning' | 'intraday' | 'review';

interface ChannelItem {
  key: 'moments' | 'group' | 'dm';
  title: string;
  badge: string;
  tip: string;
  text: string;
  chars: number;
  source_mode: string;
  compliance: {
    passed: boolean;
    hits: string[];
    reason: string;
  };
}

interface MultiChannelResponse {
  ok: boolean;
  scene: MultiChannelScene;
  scene_label: string;
  date: string;
  model: string;
  channels: ChannelItem[];
}

export interface MultiChannelCopyDrawerProps {
  open: boolean;
  onClose: () => void;
  scene: MultiChannelScene;
  sourceText: string;
  dateStr?: string;
}

const SCENE_TITLE: Record<MultiChannelScene, string> = {
  morning: '盘前早报 · 三渠道去同质化改写',
  intraday: '盘中快报 · 三渠道去同质化改写',
  review: '盘后晚报 · 三渠道去同质化改写',
};

export const MultiChannelCopyDrawer: React.FC<MultiChannelCopyDrawerProps> = ({
  open,
  onClose,
  scene,
  sourceText,
  dateStr,
}) => {
  const [clientHint, setClientHint] = useState('');
  const [mode, setMode] = useState<'ai' | 'fast'>('ai');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<MultiChannelResponse | null>(null);
  const [draftText, setDraftText] = useState(sourceText);

  useEffect(() => {
    setDraftText(sourceText);
  }, [sourceText]);

  const runRewrite = async (targetMode: 'ai' | 'fast' = mode, textOverride?: string) => {
    const bodyText = (textOverride ?? draftText ?? '').trim();
    if (bodyText.length < 15) {
      message.warning('待改写的早中晚报内容不足 15 字，请先生成或粘贴正文');
      return;
    }
    setLoading(true);
    try {
      const data = await apiFetch<MultiChannelResponse>('/api/client-copy/multi-channel', {
        method: 'POST',
        body: JSON.stringify({
          scene,
          source_text: bodyText,
          date: dateStr || '',
          client_hint: clientHint.trim(),
          use_ai: targetMode === 'ai',
        }),
      });
      setResult(data);
    } catch (e: any) {
      message.error(e?.message || '三渠道改写失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open && (sourceText || '').trim().length >= 15) {
      runRewrite(mode, sourceText);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, scene]);

  const copyOne = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(`已复制「${label}」`);
    } catch {
      message.warning('剪贴板写入失败，请手动选中复制');
    }
  };

  const modeTag = (m: string) => {
    if (m === 'ai') return <Tag color="blue" bordered={false}>AI 风格改写</Tag>;
    if (m === 'compliance_fallback') return <Tag color="orange" bordered={false}>合规拦截自动兜底</Tag>;
    return <Tag color="default" bordered={false}>极速零 Token 模板</Tag>;
  };

  return (
    <Drawer
      title={
        <Space>
          <ThunderboltOutlined style={{ color: '#2563eb' }} />
          <span>{SCENE_TITLE[scene]}</span>
        </Space>
      }
      width={680}
      open={open}
      onClose={onClose}
      destroyOnClose={false}
    >
      <Space direction="vertical" size={14} style={{ width: '100%' }}>
        <Alert
          type="info"
          showIcon
          message="一稿拆三端，彻底告别早中晚报群发同质化"
          description="系统自动结合你的个人写作 DNA 与持牌投顾合规词库，把同一份数据拆解为：朋友圈极简金句（立人设）、微信群 3 秒速览（提效率）、1对1老客破冰私聊（零群发感）。"
        />

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center', justifyContent: 'space-between' }}>
          <Segmented
            value={mode}
            onChange={(v) => {
              const next = v as 'ai' | 'fast';
              setMode(next);
              if (draftText.trim().length >= 15) runRewrite(next);
            }}
            options={[
              { label: 'AI 风格精修（叠加个人DNA）', value: 'ai' },
              { label: '极速模板（零Token）', value: 'fast' },
            ]}
          />
          <Button
            type="primary"
            icon={<ReloadOutlined />}
            loading={loading}
            onClick={() => runRewrite(mode)}
          >
            重新生成三版本
          </Button>
        </div>

        <Input
          value={clientHint}
          onChange={(e) => setClientHint(e.target.value)}
          placeholder="可选：填写1对1老客关注方向（如：高股息红利 / 半导体 / 仓位偏重），让私聊版更像熟人聊天"
          allowClear
          onPressEnter={() => runRewrite(mode)}
        />

        <Input.TextArea
          rows={3}
          value={draftText}
          onChange={(e) => setDraftText(e.target.value)}
          placeholder="可微调或粘贴任意早/中/晚报原文后点击重新生成"
          style={{ fontSize: 12.5 }}
        />

        <Spin spinning={loading} tip="正在按三渠道不同语气与合规红线拆解改写...">
          {result?.channels && result.channels.length > 0 ? (
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  驱动引擎：{result.model === 'deterministic_template' ? '本地合规确定性模板' : result.model}
                </Text>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  日期锚点：{result.date}
                </Text>
              </div>
              {result.channels.map((ch) => (
                <Card
                  key={ch.key}
                  size="small"
                  style={{ borderRadius: 10, borderColor: 'rgba(15,23,42,0.1)' }}
                  title={
                    <Space size={6} wrap>
                      <Text strong>{ch.title}</Text>
                      <Tag bordered={false}>{ch.badge}</Tag>
                      {modeTag(ch.source_mode)}
                    </Space>
                  }
                  extra={
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<CopyOutlined />}
                      onClick={() => copyOne(ch.text, ch.title)}
                    >
                      一键复制（{ch.chars}字）
                    </Button>
                  }
                >
                  <div style={{ fontSize: 12, color: '#64748b', marginBottom: 8 }}>{ch.tip}</div>
                  <Paragraph
                    style={{
                      whiteSpace: 'pre-wrap',
                      marginBottom: 8,
                      padding: '10px 12px',
                      background: '#f8fafc',
                      borderRadius: 8,
                      fontSize: 13.5,
                      lineHeight: 1.65,
                      color: '#0f172a',
                    }}
                  >
                    {ch.text}
                  </Paragraph>
                  {ch.compliance?.passed ? (
                    <Tag icon={<CheckCircleOutlined />} color="success" bordered={false}>
                      持牌投顾合规扫描通过
                    </Tag>
                  ) : (
                    <Tag icon={<WarningOutlined />} color="warning" bordered={false}>
                      合规提示：{ch.compliance?.reason}
                    </Tag>
                  )}
                </Card>
              ))}
            </Space>
          ) : (
            <div style={{ textAlign: 'center', padding: '28px 0', color: '#94a3b8' }}>
              点击上方「重新生成三版本」即可一键输出三渠道去同质化文案
            </div>
          )}
        </Spin>
      </Space>
    </Drawer>
  );
};
