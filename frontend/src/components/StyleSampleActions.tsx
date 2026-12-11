import React, { useState } from 'react';
import { Button, Drawer, Empty, List, Popconfirm, Space, Tag, Tooltip, Typography, message } from 'antd';
import { BookOutlined, DeleteOutlined, StarFilled, StarOutlined } from '@ant-design/icons';
import { apiFetch } from '../api';

const { Text, Paragraph } = Typography;

interface StyleSampleActionsProps {
  sceneType: string;
  currentContent: string;
}

export const StyleSampleActions: React.FC<StyleSampleActionsProps> = ({ sceneType, currentContent }) => {
  const [saving, setSaving] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [loadingList, setLoadingList] = useState(false);
  const [samples, setSamples] = useState<any[]>([]);
  const [justSaved, setJustSaved] = useState(false);

  const loadSamples = async () => {
    setLoadingList(true);
    try {
      const res = await apiFetch('/api/style-samples');
      setSamples(res.items || []);
    } catch (e: any) {
      message.error(e.message || '加载范文库失败');
    } finally {
      setLoadingList(false);
    }
  };

  const handleSaveSample = async () => {
    const txt = (currentContent || '').trim();
    if (txt.length < 30) {
      message.warning('当前文稿内容不足 30 字，请先生成或微调完整后再存入范文库');
      return;
    }
    setSaving(true);
    try {
      await apiFetch('/api/style-samples', {
        method: 'POST',
        body: JSON.stringify({
          scene_type: sceneType,
          content: txt,
        }),
      });
      setJustSaved(true);
      setTimeout(() => setJustSaved(false), 3000);
      message.success(`已存入「${sceneType}」个人满意范文库！后续 AI 生成将自动模仿你的行文风格与节奏`);
    } catch (e: any) {
      message.error(e.message || '保存范文失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: number) => {
    try {
      const res = await apiFetch(`/api/style-samples/${id}`, { method: 'DELETE' });
      setSamples(res.items || []);
      message.success('已移除该篇范文');
    } catch (e: any) {
      message.error(e.message || '删除失败');
    }
  };

  return (
    <>
      <Space size={6}>
        <Tooltip title="将当前微调满意的定稿存入本地范文库，下次 AI 写作会自动学习你的行文节奏与用词（去 AI 腔）">
          <Button
            size="small"
            icon={justSaved ? <StarFilled style={{ color: '#f59e0b' }} /> : <StarOutlined />}
            loading={saving}
            onClick={handleSaveSample}
          >
            存入满意范文
          </Button>
        </Tooltip>
        <Button
          size="small"
          type="text"
          icon={<BookOutlined />}
          onClick={() => {
            setDrawerOpen(true);
            loadSamples();
          }}
        >
          范文库
        </Button>
      </Space>

      <Drawer
        title="⭐ 我的满意对客范文库（Few-Shot 个人文风记忆）"
        width={520}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
      >
        <div style={{ fontSize: 12.5, color: '#475569', marginBottom: 12, lineHeight: 1.6 }}>
          说明：每次生成对客早报或盘后多场景文稿时，系统会自动抽取最多 <b>2 篇</b> 同文体历史满意定稿作为 Few-Shot 风格示范，引导大模型模仿你的短句节奏与措辞习惯（严禁模型抄袭旧日期或旧点位）。
        </div>
        {samples.length === 0 && !loadingList ? (
          <Empty description="暂未收藏满意范文，微调文稿满意后点击「存入满意范文」即可积累专属文风" />
        ) : (
          <List
            loading={loadingList}
            dataSource={samples}
            renderItem={(item: any) => (
              <List.Item
                key={item.id}
                actions={[
                  <Popconfirm key="del" title="确定移除这篇范文？" onConfirm={() => handleDelete(item.id)}>
                    <Button size="small" danger type="text" icon={<DeleteOutlined />} />
                  </Popconfirm>,
                ]}
              >
                <div style={{ width: '100%' }}>
                  <Space size={6} style={{ marginBottom: 4 }}>
                    <Tag color="geekblue">{item.scene_type}</Tag>
                    <Text type="secondary" style={{ fontSize: 11.5 }}>{item.saved_at}</Text>
                  </Space>
                  <Paragraph
                    ellipsis={{ rows: 4, expandable: true, symbol: '展开全文' }}
                    style={{ fontSize: 12.5, margin: 0, whiteSpace: 'pre-wrap', background: '#f8fafc', padding: '8px 10px', borderRadius: 6 }}
                  >
                    {item.content}
                  </Paragraph>
                </div>
              </List.Item>
            )}
          />
        )}
      </Drawer>
    </>
  );
};
