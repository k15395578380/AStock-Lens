import React, { useState } from 'react';
import { Alert, Button, Card, Input, Radio, Space, Spin, Tag, Typography, message } from 'antd';
import { CopyOutlined, RobotOutlined } from '@ant-design/icons';
import { apiFetch } from '../../api';
import { MarkdownView } from '../../components/MarkdownView';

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
    try {
      const res = await apiFetch('/api/review/client-write', {
        method: 'POST',
        body: JSON.stringify({
          date: dateStr,
          scene_type: clientScene,
          custom_focus: clientFocus,
        }),
      });
      setClientWriteResult(res);
      message.success(`已生成《${clientScene}》对客文稿`);
    } catch (e: any) {
      message.warning(e.message || '生成对客文稿失败');
    } finally {
      setClientWriteLoading(false);
    }
  };

  const displayContent = clientWriteResult?.content || aiReport?.content;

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
            />
            <Button
              size="small"
              type="primary"
              icon={<RobotOutlined />}
              loading={clientWriteLoading}
              onClick={handleClientWrite}
            >
              生成《{clientScene}》
            </Button>
          </Space.Compact>
        </Space>
      </Card>

      {clientWriteLoading || aiLoading ? (
        <div style={{ padding: '36px 0', textAlign: 'center' }}>
          <Spin tip={`正在生成面向客户的《${clientScene}》文稿...`} />
        </div>
      ) : displayContent ? (
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Space>
              <Tag color="geekblue">{clientWriteResult?.scene_type || '盘后大盘复盘'}</Tag>
              {(clientWriteResult?.model || aiReport?.model) && (
                <Tag color="blue">{clientWriteResult?.model || aiReport?.model}</Tag>
              )}
              <Text type="secondary" style={{ fontSize: 12 }}>
                生成时间：{clientWriteResult?.updated_at || aiReport?.updated_at}
              </Text>
            </Space>
            <Button size="small" icon={<CopyOutlined />} onClick={() => onCopy(displayContent, 'AI 对客文稿')}>
              复制全文
            </Button>
          </div>
          <MarkdownView content={displayContent} />
        </Space>
      ) : (
        <Alert
          type="info"
          showIcon
          message="选择上方文体（盘后/晚报/午报/早报/盘前）即可一键生成对客文稿"
          description="系统会自动带入当日大盘指数、较昨日放缩量、赚钱效应、连板阶梯、领涨板块、宽基 ETF 动向与市场催化。"
        />
      )}
    </Space>
  );
};
