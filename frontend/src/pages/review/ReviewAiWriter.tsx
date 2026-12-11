import React, { useState } from 'react';
import { Alert, Button, Card, Input, Radio, Space, Spin, Tag, Typography, message } from 'antd';
import { CopyOutlined, RobotOutlined } from '@ant-design/icons';
import { apiStreamPost } from '../../api';
import { MarkdownView } from '../../components/MarkdownView';
import { StyleSampleActions } from '../../components/StyleSampleActions';

const { Text } = Typography;

interface ReviewAiWriterProps {
  dateStr: string;
  aiReport: any;
  aiLoading: boolean;
  onCopy: (txt: string, label: string) => void;
}

export const ReviewAiWriter: React.FC<ReviewAiWriterProps> = ({ dateStr, aiReport, aiLoading, onCopy }) => {
  const [clientScene, setClientScene] = useState<string>('盘后大盘复盘');
  const [clientFocus, setClientFocus] = useState<string>('');
  const [clientWriteLoading, setClientWriteLoading] = useState<boolean>(false);
  const [clientWriteResult, setClientWriteResult] = useState<any>(null);

  const handleClientWrite = async () => {
    if (!dateStr) return;
    setClientWriteLoading(true);
    setClientWriteResult({
      scene_type: clientScene,
      content: '',
      model: '连接模型中...',
      updated_at: '正在实时生成...',
    });
    try {
      const doneRes = await apiStreamPost(
        '/api/review/client-write/stream',
        {
          date: dateStr,
          scene_type: clientScene,
          custom_focus: clientFocus,
        },
        {
          onMeta: (mdl) => {
            setClientWriteResult((prev: any) => ({ ...prev, model: mdl }));
          },
          onDelta: (_chunk, accumulated) => {
            setClientWriteResult((prev: any) => ({ ...prev, content: accumulated }));
          },
          onDone: (meta) => {
            setClientWriteResult((prev: any) => ({
              ...prev,
              model: meta.model || prev?.model,
              updated_at: meta.updated_at || new Date().toTimeString().slice(0, 8),
            }));
          },
        },
      );
      if (doneRes.content) {
        message.success(`已流式生成《${clientScene}》对客文稿`);
      }
    } catch (e: any) {
      message.warning(e.message || '生成对客文稿失败');
    } finally {
      setClientWriteLoading(false);
    }
  };

  const displayContent = clientWriteResult?.content ?? aiReport?.content;
  const activeSceneType = clientWriteResult?.scene_type || '盘后大盘复盘';

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Card size="small" style={{ background: '#f8fafc' }}>
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Space wrap>
            <Text strong style={{ fontSize: 12.5 }}>选择文体：</Text>
            <Radio.Group
              size="small"
              value={clientScene}
              onChange={(e) => setClientScene(e.target.value)}
              optionType="button"
              options={['盘后大盘复盘', '晚报', '午报', '早报', '盘前'].map((s) => ({ label: s, value: s }))}
            />
          </Space>
          <Space.Compact style={{ width: '100%' }}>
            <Input
              size="small"
              placeholder="选填：想对客户强调的重点或观察方向（如：强调控制节奏、关注量能延续）"
              value={clientFocus}
              onChange={(e) => setClientFocus(e.target.value)}
              onPressEnter={handleClientWrite}
            />
            <Button
              size="small"
              type="primary"
              icon={<RobotOutlined />}
              loading={clientWriteLoading}
              onClick={handleClientWrite}
            >
              流式生成《{clientScene}》
            </Button>
          </Space.Compact>
        </Space>
      </Card>

      {(clientWriteLoading || aiLoading) && !displayContent ? (
        <div style={{ padding: '36px 0', textAlign: 'center' }}>
          <Spin tip={`正在连接模型流式撰写《${clientScene}》文稿...`} />
        </div>
      ) : displayContent ? (
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <Space wrap>
              <Tag color="geekblue">{activeSceneType}</Tag>
              {(clientWriteResult?.model || aiReport?.model) && (
                <Tag color="blue">{clientWriteResult?.model || aiReport?.model}</Tag>
              )}
              {(clientWriteLoading || aiLoading) && <Tag color="processing">⚡ 实时输出中...</Tag>}
              <Text type="secondary" style={{ fontSize: 12 }}>
                {clientWriteResult?.updated_at || aiReport?.updated_at}
              </Text>
            </Space>
            <Space size={6}>
              <StyleSampleActions sceneType={activeSceneType} currentContent={displayContent} />
              <Button size="small" type="primary" ghost icon={<CopyOutlined />} onClick={() => onCopy(displayContent, `《${activeSceneType}》文稿`)}>
                复制全文
              </Button>
            </Space>
          </div>
          <MarkdownView content={displayContent} />
        </Space>
      ) : (
        <Alert
          type="info"
          showIcon
          message="选择上方文体（盘后/晚报/午报/早报/盘前）即可实时流式生成对客文稿"
          description="系统会自动带入当日大盘指数、较昨日放缩量、前序路标客观验真、赚钱效应、连板阶梯、宽基 ETF 动向，并参考你的「满意范文库」去除 AI 腔。"
        />
      )}
    </Space>
  );
};
