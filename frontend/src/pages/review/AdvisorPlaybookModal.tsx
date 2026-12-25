import { MemoryCenter } from './MemoryCenter';
import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Space,
  Spin,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { DeleteOutlined, SaveOutlined } from '@ant-design/icons';
import { apiFetch } from '../../api';

const { Text } = Typography;

interface PlaybookConfig {
  short_term_axis: string;
  trend_axis: string;
  long_term_axis: string;
  deduction_order: string;
  headline_style: string;
  tone_style: string;
  forbidden_phrases: string[];
  custom_notes: string;
  updated_at?: string;
}

interface LearnedMemoryItem {
  phase?: string;
  id: string;
  date: string;
  learned_rules: string[];
  headline_pattern?: string;
  verdict_pattern?: string;
  signals_pattern?: string;
  raw_headline?: string;
  raw_verdict?: string;
  updated_at?: string;
}

interface AdvisorPlaybookModalProps {
  open: boolean;
  onClose: () => void;
  onSaved?: () => void;
}

const EMPTY_PLAYBOOK: PlaybookConfig = {
  short_term_axis: '',
  trend_axis: '',
  long_term_axis: '',
  deduction_order: '',
  headline_style: '',
  tone_style: '',
  forbidden_phrases: [],
  custom_notes: '',
};

export const AdvisorPlaybookModal: React.FC<AdvisorPlaybookModalProps> = ({
  open,
  onClose,
  onSaved,
}) => {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [playbook, setPlaybook] = useState<PlaybookConfig>(EMPTY_PLAYBOOK);
  const [forbiddenText, setForbiddenText] = useState('');
  const [center,setCenter] = useState<any>({});
  const [memories, setMemories] = useState<LearnedMemoryItem[]>([]);

  const loadPlaybook = async () => {
    setLoading(true);
    try {
      const res = await apiFetch<any>('/api/review/playbook');
      const pb: PlaybookConfig = { ...EMPTY_PLAYBOOK, ...(res?.playbook || {}) };
      setCenter(res.center || {});
      setPlaybook(pb);
      setForbiddenText((pb.forbidden_phrases || []).join('、'));
      setMemories(Array.isArray(res?.memories) ? res.memories : []);
    } catch (e: any) {
      message.error(e?.message || '读取看盘心法失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      loadPlaybook();
    }
  }, [open]);

  const handleSave = async () => {
    setSaving(true);
    try {
      const phrases = forbiddenText
        .split(/[、,，\n;；]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await apiFetch<any>('/api/review/playbook', {
        method: 'PUT',
        body: JSON.stringify({
          ...playbook,
          notes: center.notes,
          forbidden_phrases: phrases,
        }),
      });
      if (res?.playbook) {
        setPlaybook(res.playbook);
        setForbiddenText((res.playbook.forbidden_phrases || []).join('、'));
      }
      if (Array.isArray(res?.memories)) {
        setMemories(res.memories);
      }
      message.success('已保存专属看盘心法，后续 AI 定调与催化归因将自动遵循');
      onSaved?.();
    } catch (e: any) {
      message.error(e?.message || '保存看盘心法失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteMemory = async (memId: string) => {
    try {
      const res = await apiFetch<any>(`/api/review/playbook/memory/${encodeURIComponent(memId)}`, {
        method: 'DELETE',
      });
      setMemories(Array.isArray(res?.memories) ? res.memories : memories.filter((m) => m.id !== memId));
      message.success('已移除该条改稿学习记忆');
    } catch (e: any) {
      message.error(e?.message || '删除记忆失败');
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={720}
      title="个人投研记忆中心"
      footer={null}
      destroyOnClose
    >
      <Spin spinning={loading}>
        <Tabs
          defaultActiveKey="playbook"
          items={[
            { key:'center',label:'研判笔记与案例',children:<MemoryCenter center={center} change={(notes:any)=>setCenter({...center,notes})} save={handleSave} saving={saving}/> },
            {
              key: 'playbook',
              label: '一、三层看盘心法（实时注入 AI）',
              children: (
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  <Alert
                    type="info"
                    showIcon
                    message="盘前、盘中、盘后共用这些研判原则。更新后，下次生成生效。"
                  />
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      1. 短期维度（短线情绪周期与连板生态）
                    </Text>
                    <Input.TextArea
                      rows={2}
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.short_term_axis}
                      onChange={(e) => setPlaybook({ ...playbook, short_term_axis: e.target.value })}
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      2. 趋势维度（指数位置与量价结构）
                    </Text>
                    <Input.TextArea
                      rows={2}
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.trend_axis}
                      onChange={(e) => setPlaybook({ ...playbook, trend_axis: e.target.value })}
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      3. 长期维度（政策风口、基本面估值、行业蓝海）
                    </Text>
                    <Input.TextArea
                      rows={2}
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.long_term_axis}
                      onChange={(e) => setPlaybook({ ...playbook, long_term_axis: e.target.value })}
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      4. 固定推导顺序（指数 → 板块 → 核心个股）
                    </Text>
                    <Input
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.deduction_order}
                      onChange={(e) => setPlaybook({ ...playbook, deduction_order: e.target.value })}
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      5. 标题风格要求（前半句核心事实/反差，后半句鲜明观点）
                    </Text>
                    <Input
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.headline_style}
                      onChange={(e) => setPlaybook({ ...playbook, headline_style: e.target.value })}
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      6. 表达语气与口吻
                    </Text>
                    <Input
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.tone_style}
                      onChange={(e) => setPlaybook({ ...playbook, tone_style: e.target.value })}
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      7. 绝对禁止的 AI 废话/条件句（用顿号或逗号分隔）
                    </Text>
                    <Input.TextArea
                      rows={2}
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={forbiddenText}
                      onChange={(e) => setForbiddenText(e.target.value)}
                      placeholder="若…、明日观察、明天先看、…才算、…才能确认、…能否…"
                    />
                  </div>
                  <div>
                    <Text strong style={{ fontSize: 12.5 }}>
                      8. 额外补充心法/近期观察（选填）
                    </Text>
                    <Input.TextArea
                      rows={2}
                      style={{ marginTop: 4, fontSize: 12.5 }}
                      value={playbook.custom_notes}
                      onChange={(e) => setPlaybook({ ...playbook, custom_notes: e.target.value })}
                      placeholder="例如：近期重点防量化冲高回落，缩量不到地量不出手..."
                    />
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 6 }}>
                    <Text type="secondary" style={{ fontSize: 11.5 }}>
                      {playbook.updated_at ? `上次更新：${playbook.updated_at}` : '已加载默认专属心法'}
                    </Text>
                    <Space>
                      <Button onClick={onClose}>关闭</Button>
                      <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSave}>
                        保存看盘心法
                      </Button>
                    </Space>
                  </div>
                </Space>
              ),
            },
            {
              key: 'memories',
              label: `二、AI 自动改稿学习记忆 (${memories.length})`,
              children: (
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  <Alert
                    type="success"
                    showIcon
                    message="每次你在长卡里手工修改标题或定调观点并自动保存时，系统会自动比对「AI 原稿 vs 你的定稿」，把改稿偏好提炼成可复用记忆并同步进写作风格库。"
                  />
                  {memories.length === 0 ? (
                    <Empty description="暂无改稿学习记录。试着在长卡中手工修改一次标题或定调，系统会自动学习你的思路。" />
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, maxHeight: 420, overflowY: 'auto' }}>
                      {memories.map((mem) => (
                        <div
                          key={mem.id}
                          style={{
                            border: '1px solid #E2E8F0',
                            borderRadius: 8,
                            padding: '10px 12px',
                            backgroundColor: '#F8FAFC',
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                            <Space size={6}>
                              <Tag color="blue">{mem.date || '近期'} · {mem.phase === 'morning' ? '盘前' : mem.phase === 'intraday' ? '盘中' : '盘后'}</Tag>
                              <Text type="secondary" style={{ fontSize: 11.5 }}>
                                {mem.updated_at || ''}
                              </Text>
                            </Space>
                            <Popconfirm
                              title="确定删除这条学习记忆？"
                              onConfirm={() => handleDeleteMemory(mem.id)}
                              okText="删除"
                              cancelText="取消"
                            >
                              <Button size="small" type="text" danger icon={<DeleteOutlined />}>
                                移除
                              </Button>
                            </Popconfirm>
                          </div>
                          {mem.raw_headline && (
                            <div style={{ fontSize: 12.2, marginBottom: 4 }}>
                              <Text strong>定稿标题：</Text>
                              <Text>{mem.raw_headline}</Text>
                            </div>
                          )}
                          {(mem as any).original?.stage_verdict && <p>AI 原稿 · {(mem as any).original.stage_verdict}</p>}
                          {mem.raw_verdict && (
                            <div style={{ fontSize: 12, color: '#334155', marginBottom: 6 }}>
                              <Text strong>定稿定调：</Text>
                              {mem.raw_verdict}
                            </div>
                          )}
                          {Array.isArray(mem.learned_rules) && mem.learned_rules.length > 0 && (
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                              {mem.learned_rules.map((r, idx) => (
                                <Tag key={idx} color="geekblue" style={{ margin: 0, whiteSpace: 'normal' }}>
                                  {r}
                                </Tag>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Spin>
    </Modal>
  );
};
