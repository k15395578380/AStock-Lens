import React, { useEffect, useRef, useState } from 'react';
import { Button, Input, Popconfirm, Space, Tag, Tooltip, Typography, message } from 'antd';
import {
  BulbOutlined,
  DeleteOutlined,
  DownOutlined,
  FilePdfOutlined,
  FileTextOutlined,
  PlusOutlined,
  SaveOutlined,
  UpOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { apiFetch } from '../../api';

const { Text } = Typography;
const { TextArea } = Input;

export interface PeriodicMaterialItem {
  id: string;
  title: string;
  source_type: string;
  filename?: string;
  char_count: number;
  digest: string;
  ai_distilled?: boolean;
  added_at?: string;
}

export interface PeriodicMaterialsState {
  granularity: string;
  period_key: string;
  advisor_thesis: string;
  items: PeriodicMaterialItem[];
  updated_at?: string;
}

interface PeriodicMaterialBoxProps {
  granularity: 'weekly' | 'monthly' | 'annual';
  periodKey: string;
  materials?: PeriodicMaterialsState;
  advisorThesis: string;
  onThesisChange: (val: string) => void;
  onMaterialsUpdated: (next: PeriodicMaterialsState) => void;
}

const THESIS_PLACEHOLDERS: Record<string, string> = {
  weekly:
    '可选（周报默认自动出 80 分初稿）：若本周有明确立场可写 1~2 句定调，例如「本周缩量轮动不改震荡中枢，下周重点观察科技主线放量承接，低位切勿盲目割肉」。',
  monthly:
    '推荐填写（月报主笔定调，3 句话即可）：例如「1. 流动性边际宽松但基本面仍处磨底期；2. 行业主线正从纯红利向业绩有支撑的出海与 AI 硬件切换；3. 下月逢放量大阳线再做结构调仓」。',
  annual:
    '强烈建议填写（年报主笔核心观点，决定整篇研报的骨架与站位）：写清你对来年宏观周期、估值水位和 2~3 条结构性主线的判断，系统将围绕你的论点组织证据与对客表达。',
};

export const PeriodicMaterialBox: React.FC<PeriodicMaterialBoxProps> = ({
  granularity,
  periodKey,
  materials,
  advisorThesis,
  onThesisChange,
  onMaterialsUpdated,
}) => {
  const [expanded, setExpanded] = useState(granularity !== 'weekly');
  const [savingThesis, setSavingThesis] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [showPasteBox, setShowPasteBox] = useState(false);
  const [pasteTitle, setPasteTitle] = useState('');
  const [pasteContent, setPasteContent] = useState('');
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setExpanded(granularity !== 'weekly');
    setShowPasteBox(false);
  }, [granularity, periodKey]);

  const items: PeriodicMaterialItem[] = materials?.items || [];
  const savedThesis = materials?.advisor_thesis || '';
  const thesisDirty = advisorThesis.trim() !== savedThesis.trim();

  const handleSaveThesis = async () => {
    if (!periodKey) return;
    setSavingThesis(true);
    try {
      const res = await apiFetch('/api/periodic-reports/materials/thesis', {
        method: 'PUT',
        body: JSON.stringify({
          granularity,
          period_key: periodKey,
          advisor_thesis: advisorThesis,
        }),
      });
      if (res?.materials) onMaterialsUpdated(res.materials);
      message.success('主笔核心定调已保存，生成研报时将作为最高优先级主轴');
    } catch (e: any) {
      message.error(e.message || '保存定调失败');
    } finally {
      setSavingThesis(false);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !periodKey) return;
    if (file.size > 15 * 1024 * 1024) {
      message.error('单个文件不能超过 15MB');
      return;
    }
    setUploading(true);
    try {
      const base64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error('读取本地文件失败'));
        reader.readAsDataURL(file);
      });
      const res = await apiFetch('/api/periodic-reports/materials', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          period_key: periodKey,
          title: file.name.replace(/\.(pdf|txt|md)$/i, ''),
          filename: file.name,
          file_base64: base64,
          auto_distill: true,
        }),
      });
      if (res?.materials) onMaterialsUpdated(res.materials);
      message.success(`已导入素材《${res?.item?.title || file.name}》${res?.item?.ai_distilled ? '（已完成 AI 脱水）' : ''}`);
    } catch (err: any) {
      message.error(err.message || '导入研报文件失败');
    } finally {
      setUploading(false);
    }
  };

  const handleAddPasteMemo = async () => {
    if (!periodKey) return;
    if (pasteContent.trim().length < 20) {
      message.warning('纪要/研报摘录内容至少 20 字');
      return;
    }
    setUploading(true);
    try {
      const res = await apiFetch('/api/periodic-reports/materials', {
        method: 'POST',
        body: JSON.stringify({
          granularity,
          period_key: periodKey,
          title: pasteTitle.trim(),
          content: pasteContent.trim(),
          source_type: 'note',
          auto_distill: true,
        }),
      });
      if (res?.materials) onMaterialsUpdated(res.materials);
      setPasteTitle('');
      setPasteContent('');
      setShowPasteBox(false);
      message.success(`已挂载纪要素材《${res?.item?.title || '外部素材'}》`);
    } catch (err: any) {
      message.error(err.message || '保存纪要素材失败');
    } finally {
      setUploading(false);
    }
  };

  const handleDeleteItem = async (itemId: string) => {
    if (!periodKey) return;
    try {
      const res = await apiFetch(
        `/api/periodic-reports/materials/${encodeURIComponent(itemId)}?granularity=${encodeURIComponent(granularity)}&period_key=${encodeURIComponent(periodKey)}`,
        { method: 'DELETE' },
      );
      if (res?.materials) onMaterialsUpdated(res.materials);
      message.success('已移除该素材');
    } catch (err: any) {
      message.error(err.message || '移除失败');
    }
  };

  return (
    <div
      style={{
        marginTop: 10,
        padding: '8px 12px',
        borderRadius: 8,
        background: granularity === 'weekly' ? '#FAFAFA' : '#FFFBEB',
        border: granularity === 'weekly' ? '1px solid #E5E7EB' : '1px solid #FDE68A',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          cursor: 'pointer',
          gap: 8,
        }}
        onClick={() => setExpanded((v) => !v)}
      >
        <Space size={8} wrap>
          <BulbOutlined style={{ color: granularity === 'weekly' ? '#475569' : '#B45309' }} />
          <Text strong style={{ fontSize: 12.5 }}>
            {granularity === 'weekly'
              ? '主笔定调与外部素材箱（周报可留空，默认全自动出稿）'
              : `主笔定调与券商研报投喂箱（${granularity === 'monthly' ? '月报' : '年报'}建议先定调再生成）`}
          </Text>
          {savedThesis && <Tag color="gold" style={{ margin: 0 }}>已定调</Tag>}
          {items.length > 0 && <Tag color="blue" style={{ margin: 0 }}>已挂载 {items.length} 份素材</Tag>}
        </Space>
        <Button type="text" size="small" icon={expanded ? <UpOutlined /> : <DownOutlined />}>
          {expanded ? '收起' : '展开投喂'}
        </Button>
      </div>

      {expanded && (
        <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
              <Text style={{ fontSize: 12, color: '#475569', fontWeight: 600 }}>
                ① 主笔 3 句话核心定调（AI 深度推理与撰稿必须严格围绕此立场展开）
              </Text>
              <Button
                size="small"
                type={thesisDirty ? 'primary' : 'default'}
                icon={<SaveOutlined />}
                loading={savingThesis}
                onClick={handleSaveThesis}
              >
                {thesisDirty ? '保存定调' : '已保存'}
              </Button>
            </div>
            <TextArea
              rows={2}
              value={advisorThesis}
              onChange={(e) => onThesisChange(e.target.value)}
              placeholder={THESIS_PLACEHOLDERS[granularity] || THESIS_PLACEHOLDERS.weekly}
              style={{ fontSize: 12.5, background: '#FFFFFF' }}
            />
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
              <Text style={{ fontSize: 12, color: '#475569', fontWeight: 600 }}>
                ② 外部研报 / 会议纪要素材（支持 PDF / TXT / MD 本地提取与自动脱水，最多 8 份）
              </Text>
              <Space size={6}>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.txt,.md"
                  style={{ display: 'none' }}
                  onChange={handleFileChange}
                />
                <Button
                  size="small"
                  icon={<UploadOutlined />}
                  loading={uploading}
                  onClick={() => fileInputRef.current?.click()}
                >
                  上传研报 PDF / TXT
                </Button>
                <Button
                  size="small"
                  icon={<PlusOutlined />}
                  onClick={() => setShowPasteBox((v) => !v)}
                >
                  {showPasteBox ? '收起粘贴框' : '粘贴纪要/摘录'}
                </Button>
              </Space>
            </div>

            {showPasteBox && (
              <div
                style={{
                  padding: 8,
                  borderRadius: 6,
                  background: '#FFFFFF',
                  border: '1px solid #E2E8F0',
                  marginBottom: 8,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 6,
                }}
              >
                <Input
                  size="small"
                  value={pasteTitle}
                  onChange={(e) => setPasteTitle(e.target.value)}
                  placeholder="素材标题（如：华泰宏观月度策略 / 光伏产业链调研纪要）"
                />
                <TextArea
                  rows={3}
                  value={pasteContent}
                  onChange={(e) => setPasteContent(e.target.value)}
                  placeholder="粘贴券商研报结论、电话会议纪要或行业景气数据（超过 1400 字时系统将自动脱水保留核心判断与硬数据）"
                  style={{ fontSize: 12 }}
                />
                <div style={{ textAlign: 'right' }}>
                  <Button size="small" type="primary" loading={uploading} onClick={handleAddPasteMemo}>
                    挂载到本期素材箱
                  </Button>
                </div>
              </div>
            )}

            {items.length > 0 ? (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {items.map((it) => (
                  <Tooltip
                    key={it.id}
                    title={
                      <div style={{ maxWidth: 360, fontSize: 11.5, whiteSpace: 'pre-wrap' }}>
                        <div style={{ fontWeight: 700, marginBottom: 4 }}>{it.title}</div>
                        {it.digest.slice(0, 260)}
                        {it.digest.length > 260 ? '...' : ''}
                      </div>
                    }
                  >
                    <div
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                        padding: '4px 8px',
                        borderRadius: 6,
                        background: '#FFFFFF',
                        border: '1px solid #CBD5E1',
                        fontSize: 12,
                      }}
                    >
                      {it.source_type === 'pdf' ? (
                        <FilePdfOutlined style={{ color: '#DC2626' }} />
                      ) : (
                        <FileTextOutlined style={{ color: '#2563EB' }} />
                      )}
                      <span style={{ fontWeight: 600, maxWidth: 180, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {it.title}
                      </span>
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        {Math.round((it.char_count || 0) / 100) / 10}k字
                      </Text>
                      {it.ai_distilled && (
                        <Tag color="cyan" style={{ margin: 0, fontSize: 10, lineHeight: '16px', padding: '0 4px' }}>
                          已脱水
                        </Tag>
                      )}
                      <Popconfirm title="确认移除该素材？" onConfirm={() => handleDeleteItem(it.id)}>
                        <DeleteOutlined style={{ color: '#94A3B8', cursor: 'pointer' }} />
                      </Popconfirm>
                    </div>
                  </Tooltip>
                ))}
              </div>
            ) : (
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                暂未挂载外部素材。上传券商月度/年度策略 PDF 或粘贴行业调研纪要后，AI 推理阶段将自动融合其中的景气度与盈利预测。
              </Text>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
